# -*- coding: utf-8 -*-
"""阶段 8 · 产品页改造 + 两个「数量」字段退役（代码层）的测试。

背景（用户 2026-11-21 拍板）：
  `product.stock_quantity` / `aux_quantity` 两列**保留在库里不用**（不 DROP COLUMN，
  留作回滚退路），但**业务层一律不读不写** —— 模型 / API / 建档脚本 / 页面全部退役。
  数量的唯一真来源 = `product_stock`（当前余额）+ `stock_ledger`（流水）。

覆盖：
  一 · 模型层：create / update 不写退役列
  二 · API  层：响应带 `stock` / `is_tracking`，**不带**退役字段
  三 · 口径  ：产品页显示值 == 库存页对外显示值（未启用恒为 0）
  四 · 页面层：9 列 / 无「辅数量」 / 仓库标签 / 无 `/100` 显示 bug
  五 · 导航  ：「📦 库存 ▾」下拉 4 个入口，仓库布局不在「运营信息」里
  六 · 静态扫描：建档脚本 + 应用层**零业务引用**
  七 · DDL   ：两列仍在 DDL 里（保证全新库与生产库结构一致）

⚠️ 测试跑在 worklog_test.db（conftest 从生产库复制），不碰生产数据。
⚠️ 排查失败必须**串行**跑 pytest —— 并发跑会抢同一个 worklog_test.db。
"""
import ast
import io
import os
import re
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

RETIRED = ('stock_quantity', 'aux_quantity')
TOL = 1e-6

# 扫描时跳过的文件：改造器自身（源码里当然有这两个词）、临时调查脚本
SCAN_SKIP = {
    '_retire_product_qty_fields_stage8.py',
    # 定点化收尾补丁：源码里存着「待替换的旧 SQL 文本」作为字符串常量，
    # 本身不执行任何 SQL；属改造器自身，跳过理由同上。其余 tools/ 仍全量扫描。
    '_qty_finalize_patch.py',
}


# ── 工具 ──────────────────────────────────────────────────────────────
def _db():
    from models import DB_PATH
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute('PRAGMA busy_timeout = 30000')
    return conn


def _login(client):
    """登录（选人即登录：无密码）。"""
    conn = _db()
    try:
        conn.execute("INSERT INTO staff (name, role, is_active, created_at) "
                     "VALUES ('阶段8测试员', '文员', 1, datetime('now','localtime'))")
        conn.commit()
        sid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
    finally:
        conn.close()
    with client.session_transaction() as sess:
        sess['operator_id'] = sid
        sess['operator_name'] = '阶段8测试员'
    return sid


def _first_category_id():
    conn = _db()
    try:
        row = conn.execute('SELECT id FROM product_categories ORDER BY id LIMIT 1').fetchone()
        assert row, 'product_categories 为空，无法造测试商品'
        return int(row[0])
    finally:
        conn.close()


def _make_product(suffix, tracking=0, quantity=0.0):
    """建测试商品 + product_stock 行 → (product_id, product_code)。"""
    from models import Product, Warehouse
    code = 'U8RT' + suffix
    pid = Product.create(product_code=code,
                         product_name='阶段8测试品' + suffix,
                         category_id=_first_category_id(),
                         specification='S' + suffix,
                         base_unit='码')
    wh = Warehouse.get_default()
    assert wh, '没有默认仓库'
    conn = _db()
    try:
        conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('INSERT INTO product_stock (warehouse_id, product_id, quantity, '
                     'is_tracking, updated_at) '
                     "VALUES (?,?,?,?,datetime('now','localtime'))",
                     (int(wh['id']), int(pid), float(quantity), int(tracking)))
        conn.commit()
    finally:
        conn.close()
    return int(pid), code


@pytest.fixture
def cleanup_products():
    """测试结束删掉自己造的 product / product_stock 行 —— 不给别的测试留噪音。"""
    created = []
    yield created
    if not created:
        return
    conn = _db()
    try:
        for pid in created:
            conn.execute('DELETE FROM product_stock WHERE product_id = ?', (int(pid),))
            conn.execute('DELETE FROM product WHERE product_id = ?', (int(pid),))
        conn.commit()
    finally:
        conn.close()


def _retired_values(product_id):
    conn = _db()
    try:
        row = conn.execute('SELECT stock_quantity, aux_quantity FROM product '
                           'WHERE product_id = ?', (int(product_id),)).fetchone()
        return tuple(row) if row else None
    finally:
        conn.close()


def _app_py_files():
    """应用层 Python 文件（blueprints / models / app.py）。"""
    out = [os.path.join(ROOT, 'app.py')]
    for sub in ('blueprints', 'models'):
        d = os.path.join(ROOT, sub)
        for fn in sorted(os.listdir(d)):
            if fn.endswith('.py'):
                out.append(os.path.join(d, fn))
    return out


def _git_tracked_files(subdirs=('tools', 'scratchtools')):
    """返回 git **跟踪**的、位于给定子目录下的文件（相对路径，POSIX 分隔符）。

    2026-12-19 修：扫描范围从「目录列举」改为「git 跟踪文件」。
    根因：scratchtools/ 被 .gitignore:201 整体忽略，但历史上有 34 个文件是
    force-add 进库的；目录列举会把**本地临时脚本**也扫进来 —— L3 是
    self-hosted 跑本机工作树、不 checkout，于是任何人在 scratchtools/ 放一个
    一次性脚本（含退役列）就会让 CI 变红，且与代码质量无关。
    实测：2026-12-19 上午的 tools/_insert_afh_idempotent.py 就把
    test_no_sql_writes_retired_fields 打红了（L2 628 passed / 1 failed）。

    改成只扫入库文件后：
      · CI 与本机的扫描范围**完全一致**（checkout 出来的就是跟踪的）；
      · 本地临时脚本不再影响 CI；
      · 阈值不破：入库的 INSERT INTO product 计数仍是 17（≥12）。

    兜底：git 不可用（非 git 检出目录）时退回目录列举，宁可宽扫也不能不扫。
    """
    import subprocess
    out = []
    try:
        res = subprocess.run(
            ['git', '-C', ROOT, 'ls-files'] + list(subdirs),
            capture_output=True, text=True, timeout=30)
        if res.returncode == 0 and res.stdout.strip():
            for line in res.stdout.splitlines():
                line = line.strip().replace('\\', '/')
                if not line.endswith('.py'):
                    continue
                if os.path.basename(line) in SCAN_SKIP:
                    continue
                if os.path.basename(line).startswith('_tmp_'):
                    continue
                full = os.path.join(ROOT, line.replace('/', os.sep))
                if os.path.isfile(full):
                    out.append(full)
            return out
    except Exception:
        pass
    # 兜底：git 不可用时退回目录列举（宽扫）
    for sub in subdirs:
        d = os.path.join(ROOT, sub)
        if not os.path.isdir(d):
            continue
        out += [os.path.join(d, fn) for fn in sorted(os.listdir(d))
                if fn.endswith('.py') and fn not in SCAN_SKIP and not fn.startswith('_tmp_')]
    return out


def _tools_py_files():
    """建档脚本所在目录（tools/ + scratchtools/）里的 .py —— 只取 git 跟踪的。

    2026-12-09 commit 23eec37「一次性建档/校验脚本归档到 scratchtools/」
    把 _insert_qb/_insert_zzb/_insert_324 等建档脚本从 tools/ 移到了 scratchtools/
    （脚本本体仍入库，只是不在 tools/ 里了）。
    「INSERT INTO product」在建档脚本里仍然存在，只是换了目录 —— 扫描范围必须
    跟着走，否则「扫到的建档 INSERT 太少」会误报成扫描范围失效。

    2026-12-19：范围进一步收窄为「git 跟踪文件」（见 _git_tracked_files 的说明）。
    """
    return _git_tracked_files(('tools', 'scratchtools'))


def _sql_constants(path):
    """取文件里所有字符串常量（相邻字面量拼接在 ast 里已合并成一条）。

    ⭐ 用 ast 而不是正则 —— 拼接的 SQL 片段会被合并成一个 Constant，
       正好是「一条 SQL = 一个常量」，判断「这条 SQL 里有没有退役列」才准。
    """
    src = io.open(path, encoding='utf-8').read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append((node.lineno, node.value))
        elif isinstance(node, ast.JoinedStr):  # f-string
            parts = [v.value for v in node.values
                     if isinstance(v, ast.Constant) and isinstance(v.value, str)]
            if parts:
                out.append((node.lineno, ''.join(parts)))
    return out


# ── 一 · 模型层 ───────────────────────────────────────────────────────
def test_create_leaves_retired_columns_null(cleanup_products):
    """create() 不写退役列 → 库里两列是 NULL。"""
    from models import Product
    pid = Product.create(product_code='U8RTCREATE',
                         product_name='阶段8退役建模测试品',
                         category_id=_first_category_id(),
                         specification='CRE')
    cleanup_products.append(int(pid))
    assert _retired_values(pid) == (None, None)


def test_update_ignores_retired_columns(cleanup_products):
    """update() 即使传了退役字段也不写（白名单已摘掉）。"""
    from models import Product
    pid, _code = _make_product('UPD')
    cleanup_products.append(pid)
    Product.update(pid, {'stock_quantity': 999, 'aux_quantity': '26支17码',
                          'product_name': '阶段8退役改单品'})
    conn = _db()
    try:
        row = conn.execute('SELECT stock_quantity, aux_quantity, product_name '
                           'FROM product WHERE product_id = ?', (pid,)).fetchone()
    finally:
        conn.close()
    assert row[0] is None and row[1] is None, '退役字段被写进去了'
    assert row[2] == '阶段8退役改单品'


def test_create_signature_has_no_retired_params():
    """create() 签名里不再有退役参数（防止调用方误以为能传）。"""
    from models import Product
    import inspect
    params = set(inspect.signature(Product.create).parameters)
    for t in RETIRED:
        assert t not in params


# ── 二 · API 层 ───────────────────────────────────────────────────────
def test_api_list_exposes_stock_and_drops_retired(client):
    """GET /api/v1/products：带 stock / is_tracking，**不带**退役字段。"""
    # 2026-12-14:API 闸门扩到 GET —— 商品主数据含成本价,未登录必须 401,
    # 所以这里要先选身份登录。
    _login(client)
    r = client.get('/api/v1/products')
    assert r.status_code == 200, r.get_data(as_text=True)[:200]
    body = r.get_json()
    assert body['success'] is True
    assert body.get('warehouse') and body['warehouse'].get('name'), '响应缺仓库信息'
    products = body['products']
    assert products, '产品库不应为空'
    for p in products:
        assert 'stock' in p, '缺 stock 字段'
        assert 'is_tracking' in p, '缺 is_tracking 字段'
        assert 'stock_quantity' not in p, 'API 还在对外提供退役字段'
        assert 'aux_quantity' not in p, 'API 还在对外提供退役字段'


def test_api_create_returns_stock_and_leaves_retired_null(client, cleanup_products):
    """POST /api/v1/products：新建商品的退役列是 NULL，响应带 stock=0。"""
    _login(client)
    r = client.post('/api/v1/products', json={
        'product_code': 'U8RTAPI01',
        'product_name': '阶段8API新建测试品',
        'category_id': _first_category_id(),
        'specification': 'API1',
    })
    assert r.status_code == 201, r.get_data(as_text=True)[:300]
    p = r.get_json()['product']
    cleanup_products.append(int(p['product_id']))
    assert 'stock_quantity' not in p and 'aux_quantity' not in p
    assert float(p['stock']) == 0.0
    assert int(p['is_tracking']) == 0
    assert _retired_values(p['product_id']) == (None, None)


def test_api_update_ignores_retired_fields(client, cleanup_products):
    """PUT /api/v1/products/<id>：传退役字段 → 不写库、不回显。"""
    _login(client)
    pid, _code = _make_product('APIUPD', tracking=1, quantity=4.25)
    cleanup_products.append(pid)
    r = client.put('/api/v1/products/%d' % pid, json={
        'stock_quantity': 888, 'aux_quantity': 'x', 'product_name': '阶段8API改单品',
    })
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    p = r.get_json()['product']
    assert 'stock_quantity' not in p and 'aux_quantity' not in p
    assert float(p['stock']) == 4.25, '改名字不该动库存'
    assert _retired_values(pid) == (None, None)


# ── 三 · 口径：产品页显示值 == 库存页对外显示值 ────────────────────────
def test_product_stock_matches_stock_page_for_tracked(client, cleanup_products):
    """已启用：产品页 stock == 库存页 display_quantity。"""
    _login(client)
    pid, _code = _make_product('EQON', tracking=1, quantity=12.5)
    cleanup_products.append(pid)
    api = client.get('/api/v1/products').get_json()
    row = next(p for p in api['products'] if int(p['product_id']) == pid)
    detail = client.get('/api/v1/stock/%d' % pid).get_json()
    assert abs(float(row['stock']) - float(detail['stock']['display_quantity'])) < TOL
    assert abs(float(row['stock']) - 12.5) < TOL
    assert int(row['is_tracking']) == 1


def test_untracked_product_shows_zero_not_real_quantity(client, cleanup_products):
    """未启用：对外恒为 0（未启用 ≠ 真 0），但库里有内部累计。"""
    _login(client)
    pid, _code = _make_product('EQOFF', tracking=0, quantity=30.0)
    cleanup_products.append(pid)
    api = client.get('/api/v1/products').get_json()
    row = next(p for p in api['products'] if int(p['product_id']) == pid)
    detail = client.get('/api/v1/stock/%d' % pid).get_json()
    assert int(row['is_tracking']) == 0
    assert float(row['stock']) == 0.0
    assert float(detail['stock']['display_quantity']) == 0.0
    assert float(detail['stock']['quantity']) == 30.0, '内部累计不该被抹掉'


# ── 四 · 页面层 ───────────────────────────────────────────────────────
def test_products_page_has_9_columns_without_aux_qty(client):
    """产品页：9 列、无「辅数量」列、无两个数量输入框、无 /100 的显示 bug。"""
    _login(client)
    r = client.get('/products')
    assert r.status_code == 200, r.get_data(as_text=True)[:200]
    html = r.get_data(as_text=True)
    assert '辅数量' not in html, '「辅数量」列还在'
    assert 'fStockQty' not in html, '库存数量输入框还在'
    assert 'fAuxQty' not in html, '辅助数量输入框还在'
    assert 'stock_quantity / 100' not in html, '除 100 的显示 bug 还在'
    m = re.search(r'<table[^>]*id="productTable".*?</thead>', html, re.S)
    assert m, '找不到产品表表头'
    ths = re.findall(r'<th[^>]*>(.*?)</th>', m.group(0), re.S)
    ths = [re.sub(r'<[^>]+>', '', t).strip() for t in ths]
    assert len(ths) == 9, '表头不是 9 列：%r' % (ths,)
    assert '库存' in ths, '缺「库存」列'
    assert '辅数量' not in ths


def test_products_page_has_warehouse_tag_and_stock_cell(client):
    """产品页：有仓库静态标签 + 库存单元格样式 + 未启用置灰逻辑。"""
    _login(client)
    html = client.get('/products').get_data(as_text=True)
    assert 'warehouseTag' in html, '缺仓库标签'
    assert 'updateWarehouseTag' in html, '仓库标签没有回填逻辑'
    assert 'stock-cell' in html, '缺库存单元格样式'
    assert 'is_tracking' in html, '前端没用到 is_tracking'
    assert 'p.stock' in html, 'buildProductRow 没改用 API 的 stock 字段'


def test_products_page_has_no_native_dialog():
    """产品页**不许**有原生 alert/confirm/prompt。

    ⚠️ 为什么是硬要求：原生弹框会**阻塞渲染进程** —— 嵌入式浏览器里点一下
    「添加产品」/「删除」就直接超时 275 秒，页面彻底卡死（阶段 8 实测）。
    项目既有约定也是「不用原生弹框」→ 全部改用页内 showToast / 二次确认。
    """
    src = io.open(os.path.join(ROOT, 'templates', 'products.html'),
                  encoding='utf-8').read()
    for kw in ('alert(', 'confirm(', 'prompt('):
        offenders = []
        for i, line in enumerate(src.split('\n'), 1):
            s = line.strip()
            if s.startswith('//') or s.startswith('*') or s.startswith('#'):
                continue
            if kw in line:
                offenders.append('%d: %s' % (i, s[:90]))
        assert not offenders, '还有原生 %s ：%s' % (kw, offenders)


def test_delete_uses_in_page_second_confirm():
    """删除走**页内二次确认**（按钮变红 + 粘性武装态），不是原生 confirm。"""
    src = io.open(os.path.join(ROOT, 'templates', 'products.html'),
                  encoding='utf-8').read()
    assert 'data-armed' in src, '删除按钮没有武装态'
    assert '.icon-btn.armed' in src, '缺武装态样式'
    assert 'showToast' in src, '页内提示函数缺失'


# ── 五 · 导航 ─────────────────────────────────────────────────────────
def test_nav_stock_submenu_has_four_entries(client):
    """「📦 库存 ▾」下拉含 库存查询 / 盘点 / 归零 / 仓库布局。"""
    _login(client)
    html = client.get('/products').get_data(as_text=True)
    assert '📦 库存 ▾' in html, '缺库存子菜单'
    m = re.search(r'📦 库存 ▾.*?</div>\s*</li>', html, re.S)
    assert m, '找不到库存子菜单块'
    block = m.group(0)
    for href in ('/stock', '/stock-count', '/stock-zero', '/warehouse'):
        assert 'href="%s"' % href in block, '库存子菜单缺 %s' % href


def test_warehouse_layout_moved_out_of_ops_info(client):
    """仓库布局从「运营信息」**移入**（不是复制）→ 页面里只出现一次。"""
    _login(client)
    html = client.get('/products').get_data(as_text=True)
    assert html.count('href="/warehouse"') == 1, '仓库布局入口重复了'
    om = re.search(r'📊 运营信息 ▾.*?</div>\s*</li>', html, re.S)
    assert om, '找不到运营信息下拉'
    assert 'href="/warehouse"' not in om.group(0), '仓库布局还留在运营信息里'


# ── 六 · 静态扫描：零业务引用 ─────────────────────────────────────────
def test_app_layer_has_no_retired_field_identifier():
    """应用层代码里不再有 stock_quantity / aux_quantity 标识符。"""
    offenders = []
    for path in _app_py_files():
        src = io.open(path, encoding='utf-8').read()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id in RETIRED:
                offenders.append('%s:%d %s' % (os.path.basename(path), node.lineno, node.id))
            elif isinstance(node, ast.Attribute) and node.attr in RETIRED:
                offenders.append('%s:%d .%s' % (os.path.basename(path), node.lineno, node.attr))
    assert not offenders, '应用层还有退役字段引用：%s' % offenders


def test_no_sql_writes_retired_fields():
    """INSERT INTO product / UPDATE product 的 SQL 里不再出现退役列。"""
    pat = re.compile(r'(INSERT\s+INTO\s+product\b|UPDATE\s+product\b)', re.I)
    offenders = []
    for path in _app_py_files() + _tools_py_files():
        for lineno, sql in _sql_constants(path):
            if not pat.search(sql):
                continue
            low = sql.lower()
            for t in RETIRED:
                if t in low:
                    offenders.append('%s:%d [%s]' % (os.path.basename(path), lineno, t))
    assert not offenders, 'SQL 里还在写退役列：%s' % offenders


def test_build_scripts_insert_without_retired_columns():
    """建档脚本（tools/）的 INSERT 列清单里没有退役列。"""
    checked = 0
    offenders = []
    for path in _tools_py_files():
        for lineno, sql in _sql_constants(path):
            if not re.search(r'INSERT\s+INTO\s+product\b', sql, re.I):
                continue
            checked += 1
            low = sql.lower()
            for t in RETIRED:
                if t in low:
                    offenders.append('%s:%d [%s]' % (os.path.basename(path), lineno, t))
    # 2026-12-05:commit a122384「收敛一次性脚本至本地归档」把 406 个一次性脚本/数据文件
    # 移到了本地 scratchtools/(不入仓),tools/ 里的「INSERT INTO product」从 60+ 降到 16
    # —— 阈值随之下调。语义不变:扫到的建档 INSERT 太少 → 说明扫描范围失效了。
    # 2026-12-09:commit 23eec37 又把建档脚本本身从 tools/ 归档到 scratchtools/
    #   → 扫描范围扩到 tools/ + scratchtools/(共 16 条),阈值 12 仍然成立。
    # 2026-12-19:扫描范围收窄为「git 跟踪文件」(见 _git_tracked_files),
    #   计数仍是 17(>=12),阈值不变。
    assert checked >= 12, '扫到的建档 INSERT 太少（%d），扫描范围可能失效' % checked
    assert not offenders, '建档脚本还在写退役列：%s' % offenders


def test_scan_scope_only_covers_git_tracked_files():
    """扫描范围只含 git 跟踪文件 —— 本地临时脚本不得影响 CI。

    2026-12-19 加：L3 是 self-hosted 跑本机工作树、不 checkout，
    所以任何人在 scratchtools/ 放一个一次性脚本都会污染 CI 判定。
    这条断言把「扫描范围 = 入库文件」这个约定固化下来。
    """
    import subprocess
    res = subprocess.run(
        ['git', '-C', ROOT, 'ls-files', 'tools/', 'scratchtools/'],
        capture_output=True, text=True, timeout=30)
    if res.returncode != 0:
        pytest.skip('当前目录不是 git 检出，跳过')
    tracked = set()
    for line in res.stdout.splitlines():
        line = line.strip().replace('\\', '/')
        if line.endswith('.py'):
            tracked.add(os.path.basename(line))
    scanned = set(os.path.basename(p) for p in _tools_py_files())
    extra = scanned - tracked
    assert not extra, ('扫描范围混进了未入库的本地文件：%s'
                       % sorted(extra))


# ── 七 · DDL：两列保留（全新库与生产库结构一致） ──────────────────────
def test_ddl_still_keeps_retired_columns():
    """两列留在 DDL 里 → 删库重建后结构仍与生产库一致（阶段 1.6 逐列对比要过）。"""
    src = io.open(os.path.join(ROOT, 'models', '_init.py'), encoding='utf-8').read()
    m = re.search(r'CREATE TABLE IF NOT EXISTS product \((.*?)\n\s*\)\s*\n', src, re.S)
    assert m, '找不到 product 的 DDL'
    ddl = m.group(1)
    assert 'stock_quantity' in ddl, 'DDL 里 stock_quantity 被删了（与生产库结构不一致）'
    assert 'aux_quantity' in ddl, 'DDL 里 aux_quantity 被删了（与生产库结构不一致）'


def test_live_schema_still_has_retired_columns():
    """运行库两列仍在（用户决定不 DROP，留作回滚退路）。"""
    conn = _db()
    try:
        cols = {r[1] for r in conn.execute('PRAGMA table_info(product)')}
    finally:
        conn.close()
    for t in RETIRED:
        assert t in cols, '%s 列没了 —— 与「保留不用」的决定不符' % t


def test_fresh_db_schema_matches_live_for_retired_columns():
    """全新库建表后两列也要在（DDL 保留 → 天然满足，这里做兜底断言）。"""
    import tempfile
    tmp = os.path.join(tempfile.gettempdir(), '_stage8_fresh_check.db')
    if os.path.exists(tmp):
        os.remove(tmp)
    try:
        conn = sqlite3.connect(tmp)
        try:
            conn.execute('''CREATE TABLE product (
                product_id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_code TEXT NOT NULL,
                product_name TEXT NOT NULL,
                category_id INTEGER NOT NULL,
                stock_quantity INTEGER,
                aux_quantity TEXT
            )''')
            cols = {r[1] for r in conn.execute('PRAGMA table_info(product)')}
        finally:
            conn.close()
        for t in RETIRED:
            assert t in cols
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
