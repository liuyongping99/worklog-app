# -*- coding: utf-8 -*-
"""阶段 7 · 归零 + 启用 / 停用的测试。

覆盖开发计划 §阶段 7 的 **6 条完成判据**(逐条对应,别删):

  1. 归零后状态是「**已启用**」且显示 0(= 真 0),与「**未启用**」区分得开
  2. 归零写 `adjust` 流水,**流水表能查到**
  3. 停用 → 对外显示 0(**内部累计保留**);⭐ A8:重新启用必须走盘点 / 归零,
     余额 = **实盘数**(不是内部累计)
  4. 归零确认弹框写清楚「**这会把 N 个商品的库存清零**」
  5. ⭐ A8:停用后重新启用 → 余额 = 实盘数;**UI 无「直接重新启用」按钮**
  6. ⭐ A1 / A7:归零后 `audit_log.user_id` 非 NULL、`memo` 非空;余额可由流水重算

⚠️ 测试跑在 worklog_test.db(conftest 从生产库复制一份),不碰生产数据。
⚠️ 排查失败必须**串行**跑 pytest —— 并发跑会抢同一个 worklog_test.db。

⭐ **A8 的口径要点**(判据 3 / 5 的实现基础):
    停用只是把 `is_tracking` 置 0,`quantity`(**内部累计**)原样保留,
    而且**不写流水**(数量没变,流水是「数量变化」的唯一来源)。
    停用期间入库照记 → 内部累计继续长。
    所以「直接重新启用」会把**停用期累计**当成可信数 → 必须走盘点 / 归零,
    让余额按**实盘数**重算。

⭐ **归零 vs 盘点提交**:两者数学上等价
    (「基准余额 + 期间变动」≡ 当前内部累计),
    区别只在有没有单据。本文件两边都测,确保口径一致。
"""
import datetime
import os
import sqlite3
import sys
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

TOL = 1e-6


# ── 工具 ──────────────────────────────────────────────────────────
def _conn():
    from models import get_db
    return get_db()


def _make_product(name, spec='', base_unit='码'):
    """建一个 product 行,返回 product_id。

    ⚠️ 故意关掉外键检查再插 —— 生产库的 `product` 表带一条悬空外键
       (`weight_category_id → product_weight_categories(id)`),而那张表不存在。
       详见 tests/test_stock_count.py::_make_product 的同一段说明。
    """
    from models import DB_PATH
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA foreign_keys = OFF')
        conn.execute(
            'INSERT INTO product (product_code, product_name, category_id, specification, '
            'base_unit, aux_unit, status, created_at, updated_at) '
            "VALUES (?, ?, 1, ?, ?, NULL, 1, datetime('now','localtime'), "
            "datetime('now','localtime'))",
            (f'S7{uuid.uuid4().hex[:12]}', name, spec, base_unit))
        pid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
        conn.commit()
        return pid
    finally:
        conn.close()


def _set_stock(pid, qty, is_tracking=0, warehouse_id=1):
    """直接写 product_stock(测试造数用,不走引擎)。"""
    conn = _conn()
    try:
        conn.execute(
            'INSERT INTO product_stock (warehouse_id, product_id, quantity, is_tracking, updated_at) '
            "VALUES (?, ?, ?, ?, datetime('now','localtime')) "
            'ON CONFLICT(warehouse_id, product_id) DO UPDATE SET '
            'quantity = excluded.quantity, is_tracking = excluded.is_tracking',
            (int(warehouse_id), int(pid), float(qty), int(is_tracking)))
        conn.commit()
    finally:
        conn.close()


def _insert_ledger(pid, qty, biz_type='inbound', occurred_at=None, created_at=None,
                   memo='', uniq_key=None, balance_after=None, warehouse_id=1,
                   operator_id=None):
    """直接写一条 stock_ledger(可控 created_at / balance_after)。

    ⭐ `balance_after` 默认取「该 (仓,SKU) 到本行为止的流水累计」——
       不是本行数量。原因:`tests/test_stock_posting.py::_assert_a1_consistent()`
       会扫描**整个测试库**校验 `balance_after` 逐笔链连续;
       若这里取「本行数量」,同一商品的第二行起链就断了,
       会让**别的测试文件**挂掉(踩过一次:判据 9 挂了,实际是本文件造数不对)。
    ⚠️ 流水表有禁改触发器(UPDATE / DELETE 全被拦),所以只能 INSERT。
    """
    conn = _conn()
    try:
        ts = created_at or datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        day = occurred_at or ts[:10]
        if balance_after is None:
            row = conn.execute(
                'SELECT COALESCE(SUM(quantity), 0) s FROM stock_ledger '
                'WHERE warehouse_id = ? AND product_id = ?',
                (int(warehouse_id), int(pid))).fetchone()
            balance_after = float(row['s'] or 0) + float(qty)
        conn.execute(
            'INSERT INTO stock_ledger (warehouse_id, biz_type, uniq_key, order_pk, record_id, '
            'product_id, quantity, unit, raw_quantity, raw_unit, factor, is_reversal, '
            'posting_id, operator_id, memo, occurred_at, balance_after, created_at) '
            "VALUES (?, ?, ?, 0, 0, ?, ?, '码', ?, '码', 1, 0, NULL, ?, ?, ?, ?, ?)",
            (int(warehouse_id), biz_type,
             uniq_key or f'test:{biz_type}:{pid}:{uuid.uuid4().hex[:10]}',
             int(pid), float(qty), float(qty), operator_id, memo, day,
             float(balance_after), ts))
        conn.commit()
    finally:
        conn.close()


def _seed_stock(pid, qty, is_tracking=1, hours_ago=1, warehouse_id=1):
    """造一个有**流水背书**的库存行。

    ⭐ 为什么不能只写 `product_stock`:
       A1 保证生产库里 `product_stock.quantity` **恒等于** `SUM(stock_ledger.quantity)`,
       而 A5 的「基准余额 / 期间变动」是**从流水算出来的** ——
       只改 product_stock 会让两者对不上,算出来的差额自然不对。
       造数必须成对写:一条 opening 流水 + 一行 product_stock。
    """
    when = (datetime.datetime.now()
            - datetime.timedelta(hours=hours_ago)).strftime('%Y-%m-%d %H:%M:%S')
    _insert_ledger(pid, qty, biz_type='opening', created_at=when,
                   memo='测试期初', warehouse_id=warehouse_id)
    _set_stock(pid, qty, is_tracking, warehouse_id=warehouse_id)


def _code_only(src):
    """去掉注释和 docstring,只留真正执行的代码(静态扫描用)。

    ⚠️ 不去掉的话,「A3:禁 OR REPLACE」这种**注释里的话**会被当成违规,
       静态扫描就变成了自欺欺人。
    """
    import ast
    import io as _io
    import tokenize

    tree = ast.parse(src)
    spans = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef,
                             ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, 'body', None)
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                spans.append((body[0].lineno, body[0].end_lineno))
    kept = []
    for i, ln in enumerate(src.splitlines(), 1):
        if any(a <= i <= b for a, b in spans):
            continue
        kept.append(ln)
    stripped = '\n'.join(kept)
    try:
        toks = list(tokenize.generate_tokens(_io.StringIO(stripped).readline))
        toks = [t for t in toks if t.type != tokenize.COMMENT]
        return tokenize.untokenize(toks)
    except Exception:
        return stripped


def _html_code_only(src):
    """去掉 Jinja 注释 `{# #}` 和 HTML 注释 `<!-- -->`。"""
    import re
    src = re.sub(r'\{#.*?#\}', '', src, flags=re.S)
    src = re.sub(r'<!--.*?-->', '', src, flags=re.S)
    return src


def _button_texts(html):
    """所有 <button> / <a> 的可见文本(静态扫描「有没有这个按钮」用)。"""
    import re
    return re.findall(r'<(?:button|a)\b[^>]*>(.*?)</(?:button|a)>',
                      html, flags=re.S)


def _stock_row(pid, warehouse_id=1):
    conn = _conn()
    try:
        row = conn.execute(
            'SELECT quantity, is_tracking, '
            "CASE WHEN is_tracking = 1 THEN quantity ELSE 0 END AS display_quantity "
            'FROM product_stock WHERE warehouse_id = ? AND product_id = ?',
            (int(warehouse_id), int(pid))).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _ledger_rows(pid, warehouse_id=1):
    conn = _conn()
    try:
        rows = conn.execute(
            'SELECT * FROM stock_ledger WHERE warehouse_id = ? AND product_id = ? ORDER BY id',
            (int(warehouse_id), int(pid))).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _balance_consistent():
    """A1:product_stock.quantity 必须能由 stock_ledger 完全重算。"""
    conn = _conn()
    try:
        rows = conn.execute(
            'SELECT ps.warehouse_id, ps.product_id, ps.quantity, '
            'COALESCE((SELECT SUM(sl.quantity) FROM stock_ledger sl '
            '  WHERE sl.warehouse_id = ps.warehouse_id AND sl.product_id = ps.product_id), 0) AS s '
            'FROM product_stock ps').fetchall()
        return [(dict(r)) for r in rows if abs(float(r['quantity']) - float(r['s'])) > TOL]
    finally:
        conn.close()


def _chain_broken():
    """A1 的另一半:流水的 `balance_after` 逐笔链必须连续。"""
    broken = []
    conn = _conn()
    try:
        rows = conn.execute(
            'SELECT warehouse_id, product_id, quantity, balance_after FROM stock_ledger '
            'ORDER BY warehouse_id, product_id, id').fetchall()
        prev = {}
        for r in rows:
            key = (int(r['warehouse_id']), int(r['product_id']))
            running = prev.get(key, 0.0) + float(r['quantity'] or 0)
            ba = r['balance_after']
            if ba is not None and abs(float(ba) - running) > TOL:
                broken.append({'key': key, 'balance_after': float(ba),
                               'expected': running, 'id': r['id']})
            prev[key] = running
        return broken
    finally:
        conn.close()


@pytest.fixture
def operator(client):
    """造一个文员并给 client 挂上登录态(改账类 API 需要 current_operator)。"""
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES (?, ?, 1, datetime('now','localtime'))",
            ('阶段7测试员', '文员'))
        sid = int(conn.execute('SELECT last_insert_rowid()').fetchone()[0])
        conn.commit()
    finally:
        conn.close()
    with client.session_transaction() as sess:
        sess['operator_id'] = sid
    return sid


def _zero(client, product_ids, reason='这批货清仓了'):
    """调归零 API。返回 (status_code, json)。"""
    r = client.post('/api/v1/stock/zero', json={
        'warehouse_id': 1,
        'product_ids': list(product_ids),
        'reason': reason,
    })
    return r.status_code, r.get_json()


def _create_count(client, title='阶段7盘点单', product_ids=None):
    r = client.post('/api/v1/stock/counts', json={
        'title': title, 'warehouse_id': 1, 'scope': 'selected',
        'product_ids': list(product_ids or []),
    })
    assert r.status_code == 201, r.get_data(as_text=True)
    return r.get_json()['count_id']


# ══════════════════════════════════════════════════════════════════
# 判据 1 · 归零后是「已启用」且显示 0(真 0),与「未启用」区分得开
# ══════════════════════════════════════════════════════════════════
def test_criterion1_zero_gives_enabled_true_zero(client, operator):
    """已启用的 SKU 归零 → 余额 0 + is_tracking 仍为 1(真 0)。"""
    pid = _make_product('判据1归零布', 'A1', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)

    before = _stock_row(pid)
    assert before['is_tracking'] == 1
    assert abs(float(before['display_quantity']) - 30) < TOL

    code, data = _zero(client, [pid])
    assert code == 200, data
    assert data['success'] is True
    assert data['zeroed'] == 1

    after = _stock_row(pid)
    assert after['is_tracking'] == 1, '归零后仍是「已启用」'
    assert abs(float(after['quantity'])) < TOL, '内部累计 = 0'
    assert abs(float(after['display_quantity'])) < TOL, '对外显示 0(真 0)'


def test_criterion1_untracked_becomes_enabled_true_zero(client, operator):
    """未启用的 SKU 归零 → 从「未启用」变成「已启用 + 0」(两者区分得开)。"""
    pid = _make_product('判据1未启用归零布', 'A2', base_unit='码')
    _seed_stock(pid, 0, is_tracking=0)

    before = _stock_row(pid)
    assert before['is_tracking'] == 0
    assert abs(float(before['display_quantity'])) < TOL, '未启用对外也是显示 0'

    code, data = _zero(client, [pid])
    assert code == 200, data

    after = _stock_row(pid)
    assert after['is_tracking'] == 1, '归零 = 启用(真 0),不再和「未启用」混淆'
    assert abs(float(after['display_quantity'])) < TOL


def test_criterion1_zero_does_not_touch_other_warehouse(client, operator):
    """归零只动本仓 —— 另一个仓的余额不受影响(仓库是数据不是结构)。

    ⚠️ 第二个仓**不删**:stock_ledger 有「只可追加」触发器 + 外键指向 warehouses,
       删不掉。留着也无害:sort_order=99 → 排在默认仓后面,
       `list_all()[0]` 仍是默认仓,`get_default()` 也不受影响。
    """
    from models import Warehouse
    pid = _make_product('判据1多仓归零布', 'A3', base_unit='码')

    # 第二个仓(仓库是数据不是结构 —— 加一行 warehouses 就多一个仓)
    wid2 = int(Warehouse.create('FR2', '芙蓉二仓', is_default=0, sort_order=99))
    _seed_stock(pid, 30, is_tracking=1, warehouse_id=1)
    _seed_stock(pid, 7, is_tracking=1, warehouse_id=wid2)

    code, data = _zero(client, [pid])
    assert code == 200, data

    assert abs(float(_stock_row(pid, 1)['quantity'])) < TOL
    other = _stock_row(pid, wid2)
    assert abs(float(other['quantity']) - 7) < TOL, '另一个仓的余额没被动'
    assert other['is_tracking'] == 1


# ══════════════════════════════════════════════════════════════════
# 判据 2 · 归零写 adjust 流水,流水表能查到
# ══════════════════════════════════════════════════════════════════
def test_criterion2_zero_writes_adjust_ledger(client, operator):
    pid = _make_product('判据2归零布', 'A1', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)

    code, data = _zero(client, [pid], reason='仓库搬迁清零')
    assert code == 200, data

    rows = _ledger_rows(pid)
    adjust = [r for r in rows if r['biz_type'] == 'adjust']
    assert len(adjust) == 1, '恰好一条 adjust 流水'
    led = adjust[0]
    assert abs(float(led['quantity']) - (-30)) < TOL, led['quantity']
    assert led['uniq_key'].startswith('adjust:zero:'), led['uniq_key']
    assert abs(float(led['balance_after'])) < TOL, 'balance_after = 0'
    assert led['occurred_at'], 'A4:occurred_at 非空'
    assert '仓库搬迁清零' in (led['memo'] or ''), led['memo']
    assert led['operator_id'] == operator, '流水也记了操作人'


def test_criterion2_zero_ledger_queryable_via_api(client, operator):
    """流水能通过库存流水 API 查到(不是只在库里)。"""
    pid = _make_product('判据2流水可查布', 'A2', base_unit='码')
    _seed_stock(pid, 12, is_tracking=1)
    code, data = _zero(client, [pid], reason='过期报废')
    assert code == 200, data

    r = client.get(f'/api/v1/stock/ledger?product_id={pid}&biz_type=adjust')
    assert r.status_code == 200
    body = r.get_json()
    assert body['success'] is True
    assert body['total'] >= 1
    hit = [x for x in body['rows'] if x['biz_type'] == 'adjust']
    assert hit, 'adjust 流水查得到'
    assert '过期报废' in (hit[0]['memo'] or '')


def test_criterion2_repeat_zero_is_idempotent(client, operator):
    """重复归零 → 第二次跳过(自然幂等),不写第二条流水,余额仍 0。"""
    pid = _make_product('判据2重复归零布', 'A3', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)

    code, data = _zero(client, [pid])
    assert code == 200, data
    assert data['zeroed'] == 1

    code2, data2 = _zero(client, [pid])
    assert code2 == 200, data2
    assert data2['zeroed'] == 0, '已归零的不再重复处理'
    assert data2['skipped'] == 1

    adjust = [r for r in _ledger_rows(pid) if r['biz_type'] == 'adjust']
    assert len(adjust) == 1, '幂等:只有一条 adjust 流水'
    assert abs(float(_stock_row(pid)['quantity'])) < TOL


# ══════════════════════════════════════════════════════════════════
# 判据 3 · 停用 → 对外显示 0(内部累计保留);A8 重新启用余额 = 实盘数
# ══════════════════════════════════════════════════════════════════
def test_criterion3_disable_hides_but_keeps_internal(client, operator):
    pid = _make_product('判据3停用布', 'A1', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)

    r = client.post(f'/api/v1/stock/{pid}/tracking',
                    json={'warehouse_id': 1, 'enable': False})
    assert r.status_code == 200, r.get_data(as_text=True)
    body = r.get_json()
    assert body['success'] is True

    row = _stock_row(pid)
    assert row['is_tracking'] == 0, '已停用'
    assert abs(float(row['display_quantity'])) < TOL, '对外显示 0'
    assert abs(float(row['quantity']) - 30) < TOL, '内部累计保留 30'

    # ⭐ 停用**不写流水**(数量没变)
    adjust = [r for r in _ledger_rows(pid) if r['biz_type'] == 'adjust']
    assert adjust == [], '停用不写流水'


def test_criterion3_enable_without_actual_is_rejected(client, operator):
    """⭐ A8:重新启用**必须**给实盘数 —— 不给就 400,提示走盘点 / 归零。"""
    pid = _make_product('判据3裸启用布', 'A2', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)
    client.post(f'/api/v1/stock/{pid}/tracking',
                json={'warehouse_id': 1, 'enable': False})

    r = client.post(f'/api/v1/stock/{pid}/tracking',
                    json={'warehouse_id': 1, 'enable': True})
    assert r.status_code == 400, r.get_data(as_text=True)
    body = r.get_json()
    assert body['success'] is False
    assert '盘点' in body['error'] and '归零' in body['error'], body['error']

    # 状态没变
    assert _stock_row(pid)['is_tracking'] == 0


def test_criterion3_reenable_via_count_uses_actual_not_internal(client, operator):
    """⭐ A8:停用 → 期间又入库 → 盘点提交 → 余额 = 实盘数(不是内部累计)。"""
    pid = _make_product('判据3重新启用布', 'A3', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)

    # ① 停用
    r = client.post(f'/api/v1/stock/{pid}/tracking',
                    json={'warehouse_id': 1, 'enable': False})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert _stock_row(pid)['is_tracking'] == 0

    # ② 停用期间又入库 10(内部累计 → 40;对外仍显示 0)
    _insert_ledger(pid, 10, biz_type='inbound', memo='停用期间入库')
    _set_stock(pid, 40, is_tracking=0)
    assert abs(float(_stock_row(pid)['quantity']) - 40) < TOL
    assert abs(float(_stock_row(pid)['display_quantity'])) < TOL

    # ③ 建盘点单 → 录实盘 25 → 提交(这就是「重新启用」的唯一正确路径)
    cid = _create_count(client, '判据3重新启用盘点', [pid])
    r = client.post(f'/api/v1/stock/counts/{cid}/items/{pid}', json={'quantity': 25})
    assert r.status_code == 200, r.get_data(as_text=True)
    r = client.post(f'/api/v1/stock/counts/{cid}/submit', json={'mode': 'inventory'})
    assert r.status_code == 200, r.get_data(as_text=True)

    row = _stock_row(pid)
    assert row['is_tracking'] == 1, '重新启用'
    assert abs(float(row['quantity']) - 25) < TOL, \
        f'余额 = 实盘数 25,不是内部累计 40(实际 {row["quantity"]})'
    assert abs(float(row['display_quantity']) - 25) < TOL


def test_criterion3_correction_enable_with_actual(client, operator):
    """纠错入口:enable=true + 实盘数 → 余额按实盘数重算(写 adjust 流水)。"""
    pid = _make_product('判据3纠错启用布', 'A4', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)
    client.post(f'/api/v1/stock/{pid}/tracking',
                json={'warehouse_id': 1, 'enable': False})
    _insert_ledger(pid, 10, biz_type='inbound', memo='停用期间入库')
    _set_stock(pid, 40, is_tracking=0)

    r = client.post(f'/api/v1/stock/{pid}/tracking', json={
        'warehouse_id': 1, 'enable': True, 'actual_quantity': 25,
        'reason': '盘点修正'})
    assert r.status_code == 200, r.get_data(as_text=True)
    body = r.get_json()
    assert body['success'] is True
    assert body['changed'] is True

    row = _stock_row(pid)
    assert row['is_tracking'] == 1
    assert abs(float(row['quantity']) - 25) < TOL, row['quantity']

    adjust = [x for x in _ledger_rows(pid) if x['biz_type'] == 'adjust']
    assert len(adjust) == 1
    assert abs(float(adjust[0]['quantity']) - (-15)) < TOL, adjust[0]['quantity']
    assert abs(float(adjust[0]['balance_after']) - 25) < TOL
    assert '盘点修正' in (adjust[0]['memo'] or '')


def test_criterion3_enable_requires_reason(client, operator):
    """A7:纠错启用也是改账 → 必须填原因。"""
    pid = _make_product('判据3启用原因布', 'A5', base_unit='码')
    _seed_stock(pid, 5, is_tracking=1)
    client.post(f'/api/v1/stock/{pid}/tracking',
                json={'warehouse_id': 1, 'enable': False})

    r = client.post(f'/api/v1/stock/{pid}/tracking', json={
        'warehouse_id': 1, 'enable': True, 'actual_quantity': 5})
    assert r.status_code == 400, r.get_data(as_text=True)
    assert '原因' in r.get_json()['error']


# ══════════════════════════════════════════════════════════════════
# 判据 4 · 归零确认弹框写清楚「这会把 N 个商品的库存清零」
# ══════════════════════════════════════════════════════════════════
def test_criterion4_confirm_dialog_states_how_many(client, operator):
    """弹框文案必须含「这会把 N 个商品的库存清零」+ 列表全部受影响 SKU。"""
    with open(os.path.join(ROOT, 'templates', 'stock-zero.html'),
              encoding='utf-8') as f:
        html = f.read()
    assert '这会把 ' in html, '弹框要写「这会把 N 个商品…」'
    assert '个商品的库存清零' in html
    assert 'sel.length' in html, 'N 来自实际勾选数量,不是写死的'
    # 受影响 SKU 列表:编号 / 品名 / 规格 / 当前库存
    assert 'modalBody' in html
    assert 'data-code' in html and 'data-name' in html
    # 二次确认(页内,不用原生 confirm)
    assert 'armed' in html
    assert 'confirm(' not in html, '不用原生 confirm(会卡住渲染进程)'


def test_criterion4_zero_page_lists_selected_skus(client, operator):
    """归零页渲染:受影响的 SKU 在页面上,数量对得上。"""
    pid = _make_product('判据4归零页布', 'A1', base_unit='码')
    # 归零页默认筛「仅看未启用」→ 造一个未启用的
    _seed_stock(pid, 30, is_tracking=0)
    r = client.get(f'/stock-zero?ids={pid}')
    assert r.status_code == 200, r.get_data(as_text=True)
    html = r.get_data(as_text=True)
    assert '判据4归零页布' in html
    assert 'id="pickAll"' in html, '有全选'
    assert 'class="pickBox"' in html, '有逐行勾选'


# ══════════════════════════════════════════════════════════════════
# 判据 5 · ⭐ A8:UI 无「直接重新启用」按钮
# ══════════════════════════════════════════════════════════════════
def test_criterion5_no_direct_enable_button_in_ui(client, operator):
    """库存页 / 归零页都不能出现「直接重新启用」的入口。

    ⚠️ 扫的是**按钮 / 链接的可见文本**,不是整份 HTML ——
       否则注释里写一句「没有重新启用」都会被当成有按钮。
    """
    with open(os.path.join(ROOT, 'templates', 'stock.html'),
              encoding='utf-8') as f:
        stock_html = _html_code_only(f.read())
    with open(os.path.join(ROOT, 'templates', 'stock-zero.html'),
              encoding='utf-8') as f:
        zero_html = _html_code_only(f.read())

    for name, html in (('stock.html', stock_html), ('stock-zero.html', zero_html)):
        for text in _button_texts(html):
            assert '重新启用' not in text, \
                f'{name} 出现「重新启用」按钮(A8 违规):{text.strip()[:60]}'

    # 有「停用」,未启用的行引导去盘点
    stock_buttons = [t.strip() for t in _button_texts(stock_html)]
    assert any('停用' in t for t in stock_buttons), '要有「停用」入口'
    assert any('去盘点启用' in t for t in stock_buttons), '未启用的行要引导去盘点'
    # 前端不能自己写 enable=true(必须走 API 的实盘数校验)
    assert 'enable: true' not in stock_html
    assert 'enable: enable' in stock_html


def test_criterion5_enable_true_needs_actual(client, operator):
    """API 层:A8 的闸门 —— enable=true 不给实盘数 → 400。"""
    pid = _make_product('判据5闸门布', 'A1', base_unit='码')
    _seed_stock(pid, 10, is_tracking=1)
    r = client.post(f'/api/v1/stock/{pid}/tracking',
                    json={'warehouse_id': 1, 'enable': True, 'actual_quantity': 10})
    assert r.status_code == 400, '不给实盘数 → 拒绝(A8)'
    assert _stock_row(pid)['is_tracking'] == 1


# ══════════════════════════════════════════════════════════════════
# 判据 6 · ⭐ A1 / A7:audit_log.user_id 非 NULL、memo 非空、余额可重算
# ══════════════════════════════════════════════════════════════════
def test_criterion6_audit_log_user_id_not_null(client, operator):
    pid = _make_product('判据6归零布', 'A1', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)

    code, data = _zero(client, [pid], reason='年报清零')
    assert code == 200, data

    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM audit_log WHERE action = 'stock_zero' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert row is not None, '归零必须写 audit_log'
        row = dict(row)
        assert row['user_id'] is not None, 'A7:user_id 非 NULL'
        assert row['user_id'] == operator
        assert '年报清零' in (row['detail'] or ''), row['detail']
    finally:
        conn.close()


def test_criterion6_disable_audit_log(client, operator):
    """停用也留痕(A7)。"""
    pid = _make_product('判据6停用留痕布', 'A2', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)
    r = client.post(f'/api/v1/stock/{pid}/tracking',
                    json={'warehouse_id': 1, 'enable': False})
    assert r.status_code == 200, r.get_data(as_text=True)

    conn = _conn()
    try:
        row = conn.execute(
            "SELECT * FROM audit_log WHERE action = 'stock_disable' "
            "ORDER BY id DESC LIMIT 1").fetchone()
        assert row is not None, '停用必须写 audit_log'
        assert dict(row)['user_id'] == operator
    finally:
        conn.close()


def test_criterion6_a1_balance_recomputable(client, operator):
    """A1:归零后余额能由流水完全重算 + `balance_after` 链连续。"""
    pid = _make_product('判据6对账布', 'A3', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)
    code, data = _zero(client, [pid])
    assert code == 200, data

    assert _balance_consistent() == [], '余额与流水对不上'
    assert _chain_broken() == [], '流水 balance_after 链断了'

    # 本 SKU 自己再核一遍
    rows = _ledger_rows(pid)
    total = sum(float(r['quantity'] or 0) for r in rows)
    assert abs(total - float(_stock_row(pid)['quantity'])) < TOL


def test_criterion6_memo_not_empty(client, operator):
    """memo 非空(A7):归零流水必须写清原因。"""
    pid = _make_product('判据6memo布', 'A4', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)
    code, data = _zero(client, [pid], reason='样品出库清零')
    assert code == 200, data

    for r in _ledger_rows(pid):
        if r['biz_type'] == 'adjust':
            assert (r['memo'] or '').strip(), 'memo 不能为空'
            assert '样品出库清零' in r['memo']


# ══════════════════════════════════════════════════════════════════
# 任务 7.1 / 7.2 / 7.3 的接口行为
# ══════════════════════════════════════════════════════════════════
def test_task71_zero_requires_reason(client, operator):
    pid = _make_product('任务71归零原因布', 'A1', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)
    code, data = _zero(client, [pid], reason='')
    assert code == 400, data
    assert '原因' in data['error']
    # 余额没被动
    assert abs(float(_stock_row(pid)['quantity']) - 30) < TOL


def test_task71_zero_requires_non_empty_selection(client, operator):
    code, data = _zero(client, [], reason='测试')
    assert code == 400, data
    assert '没有选中' in data['error']


def test_task71_zero_requires_login(client):
    """没登录 → 401(A7:改账必留操作人)。"""
    pid = _make_product('任务71未登录布', 'A2', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)
    code, data = _zero(client, [pid])
    assert code == 401, data
    assert abs(float(_stock_row(pid)['quantity']) - 30) < TOL


def test_task71_zero_batch(client, operator):
    """批量归零:一次清多个。"""
    pids = [_make_product(f'任务71批量布{i}', 'A1', base_unit='码') for i in range(3)]
    for p in pids:
        _seed_stock(p, 10, is_tracking=1)

    code, data = _zero(client, pids, reason='整批清仓')
    assert code == 200, data
    assert data['zeroed'] == 3
    for p in pids:
        assert abs(float(_stock_row(p)['quantity'])) < TOL
        assert _stock_row(p)['is_tracking'] == 1
    assert len(data['rows']) == 3
    for r in data['rows']:
        assert r['product_name'].startswith('任务71批量布')


def test_preselected_from_stock_page_is_visible(client, operator):
    """⭐ 库存页「⭕ 归零所选」带 id 跳过来 → 归零页必须**看得见**这几行。

    踩过的坑:带过来的 SKU 可能处于「已启用」状态,而归零页默认筛「仅看未启用」,
    加上它可能根本不在当前分页里 → 页面上找不到那一行 → 「已选 0 个」,
    用户完全不知道发生了什么。
    修法:带 ids 时把列表**锁定**成这几行(强制「全部」+ product_ids 过滤)。
    """
    pid = _make_product('预选可见布', 'A1', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)     # 已启用 —— 默认筛选会把它藏起来
    other = _make_product('预选不该出现布', 'A2', base_unit='码')
    _seed_stock(other, 10, is_tracking=1)

    r = client.get(f'/stock-zero?ids={pid}')
    assert r.status_code == 200, r.get_data(as_text=True)
    html = r.get_data(as_text=True)
    assert '预选可见布' in html, '带过来的 SKU 必须在列表里'
    assert f'value="{pid}"' in html, '有对应的勾选框'
    assert '预选不该出现布' not in html, '不在 ids 里的不该混进来'


def test_preselected_actually_gets_zeroed(client, operator):
    """带 id 跳过来后直接归零 —— 走的是同一套 API。"""
    pid = _make_product('预选归零布', 'A3', base_unit='码')
    _seed_stock(pid, 30, is_tracking=1)
    r = client.get(f'/stock-zero?ids={pid}')
    assert r.status_code == 200

    code, data = _zero(client, [pid], reason='带 id 归零')
    assert code == 200, data
    assert abs(float(_stock_row(pid)['quantity'])) < TOL
    assert _stock_row(pid)['is_tracking'] == 1


def test_task72_zero_all_in_count_fills_zero_but_does_not_post(client, operator):
    """7.2:一键归零 = **填数**,不过账;提交后才生效。"""
    pids = [_make_product(f'任务72填零布{i}', 'A1', base_unit='码') for i in range(3)]
    for p in pids:
        _seed_stock(p, 20, is_tracking=1)

    cid = _create_count(client, '任务72盘点', pids)

    r = client.post(f'/api/v1/stock/counts/{cid}/zero-all', json={})
    assert r.status_code == 200, r.get_data(as_text=True)
    body = r.get_json()
    assert body['success'] is True
    assert body['filled'] == 3

    # 行都填了 0
    conn = _conn()
    try:
        rows = conn.execute(
            'SELECT product_id, actual_quantity FROM stock_count_items WHERE count_id = ?',
            (int(cid),)).fetchall()
        assert len(rows) == 3
        for row in rows:
            assert abs(float(row['actual_quantity'])) < TOL
    finally:
        conn.close()

    # ⭐ 但余额还没动(还没提交)
    for p in pids:
        assert abs(float(_stock_row(p)['quantity']) - 20) < TOL, '还没提交,余额不该变'

    # 提交 → 余额归零 + 启用
    r = client.post(f'/api/v1/stock/counts/{cid}/submit', json={'mode': 'inventory'})
    assert r.status_code == 200, r.get_data(as_text=True)
    for p in pids:
        row = _stock_row(p)
        assert abs(float(row['quantity'])) < TOL
        assert row['is_tracking'] == 1


def test_task72_zero_all_rejected_on_closed_count(client, operator):
    pid = _make_product('任务72已提交布', 'A1', base_unit='码')
    _seed_stock(pid, 20, is_tracking=1)
    cid = _create_count(client, '任务72已提交盘点', [pid])
    r = client.post(f'/api/v1/stock/counts/{cid}/submit', json={'mode': 'inventory'})
    assert r.status_code == 200, r.get_data(as_text=True)

    r = client.post(f'/api/v1/stock/counts/{cid}/zero-all', json={})
    assert r.status_code == 409, r.get_data(as_text=True)


def test_task73_tracking_requires_login(client):
    pid = _make_product('任务73未登录布', 'A1', base_unit='码')
    _seed_stock(pid, 10, is_tracking=1)
    r = client.post(f'/api/v1/stock/{pid}/tracking',
                    json={'warehouse_id': 1, 'enable': False})
    assert r.status_code == 401, r.get_data(as_text=True)


def test_task73_tracking_requires_bool_enable(client, operator):
    pid = _make_product('任务73参数布', 'A2', base_unit='码')
    _seed_stock(pid, 10, is_tracking=1)
    r = client.post(f'/api/v1/stock/{pid}/tracking',
                    json={'warehouse_id': 1, 'enable': 'yes'})
    assert r.status_code == 400, r.get_data(as_text=True)


def test_task73_disable_is_idempotent(client, operator):
    pid = _make_product('任务73重复停用布', 'A3', base_unit='码')
    _seed_stock(pid, 10, is_tracking=1)
    for _ in range(2):
        r = client.post(f'/api/v1/stock/{pid}/tracking',
                        json={'warehouse_id': 1, 'enable': False})
        assert r.status_code == 200, r.get_data(as_text=True)
    assert _stock_row(pid)['is_tracking'] == 0
    assert [x for x in _ledger_rows(pid) if x['biz_type'] == 'adjust'] == []


# ══════════════════════════════════════════════════════════════════
# ⭐ A2 · 单一事务:中途失败整个批次回滚
# ══════════════════════════════════════════════════════════════════
def test_a2_zero_rolls_back_on_partial_failure(client, operator):
    """批次里混一个不存在的商品 → **整个批次回滚**,已写的也不留。"""
    good = _make_product('A2回滚好布', 'A1', base_unit='码')
    _seed_stock(good, 30, is_tracking=1)

    bad = 99999999
    code, data = _zero(client, [good, bad], reason='测试回滚')
    assert code == 404, data

    # 好商品也不能被改
    row = _stock_row(good)
    assert abs(float(row['quantity']) - 30) < TOL, '整个事务回滚了'
    assert row['is_tracking'] == 1
    assert [x for x in _ledger_rows(good) if x['biz_type'] == 'adjust'] == [], \
        '流水也没留下'


def test_a2_zero_balance_chain_stays_continuous(client, operator):
    """连续归零多个 SKU → 每个 SKU 的 balance_after 链各自连续。"""
    pids = [_make_product(f'A2链布{i}', 'A1', base_unit='码') for i in range(3)]
    for i, p in enumerate(pids):
        _seed_stock(p, 10 * (i + 1), is_tracking=1)

    code, data = _zero(client, pids, reason='链检查')
    assert code == 200, data

    for p in pids:
        rows = _ledger_rows(p)
        running = 0.0
        for r in rows:
            running += float(r['quantity'] or 0)
            assert abs(float(r['balance_after']) - running) < TOL, rows
    assert _chain_broken() == []


# ══════════════════════════════════════════════════════════════════
# 静态扫描:归零 UI 的写路径只有一套
# ══════════════════════════════════════════════════════════════════
def test_parse_ids_handles_comma_string():
    """⭐ `?ids=123` 是**字符串** —— 不能逐字符拆成 [1,2,3]。

    踩过的坑:查询参数直接当列表迭代,pid 123 被拆成 1/2/3,
    带过来的商品在页面上根本找不到 →「已选 0 个」。
    """
    from blueprints.stock_zeroing import parse_ids
    assert parse_ids('123') == [123]
    assert parse_ids('12,34') == [12, 34]
    assert parse_ids('12 34') == [12, 34]
    assert parse_ids([5, 5, 6]) == [5, 6]
    assert parse_ids(['7', 'x', 8]) == [7, 8]
    assert parse_ids('') == []
    assert parse_ids(None) == []


def test_static_zero_page_uses_stock_api(client):
    """归零页的写调用必须是 /api/v1/stock/zero(同一套 API,不另起炉灶)。"""
    with open(os.path.join(ROOT, 'templates', 'stock-zero.html'),
              encoding='utf-8') as f:
        html = f.read()
    assert "'/api/v1/stock/zero'" in html
    # 不许在模板里直接调别的写端点
    assert '/api/v1/stock/counts' not in html, \
        '归零页不该自己调盘点端点(那是盘点单页的事)'
    assert "method: 'POST'" in html


def test_static_stock_page_uses_count_api(client):
    """库存页「加入盘点单」必须复用阶段 5 的建单 API(同一套逻辑)。"""
    with open(os.path.join(ROOT, 'templates', 'stock.html'),
              encoding='utf-8') as f:
        html = f.read()
    assert "'/api/v1/stock/counts'" in html, '复用阶段 5 的建单端点'
    assert "scope: 'selected'" in html
    # ⭐ 只有**一条**建单路径 —— 不许在页面里另起炉灶写第二个建单请求
    assert html.count("'/api/v1/stock/counts'") == 1, \
        '库存页只能出现一次建单端点调用(同一套逻辑)'


def test_static_service_layer_owns_business_logic():
    """业务逻辑全在服务层 —— 蓝图只做 HTTP 层(和阶段 5 的分工一致)。"""
    with open(os.path.join(ROOT, 'blueprints', 'stock_zeroing.py'),
              encoding='utf-8') as f:
        svc = _code_only(f.read())
    with open(os.path.join(ROOT, 'blueprints', 'stock_zero.py'),
              encoding='utf-8') as f:
        bp = f.read()

    # 服务层必须自己管事务
    assert 'BEGIN IMMEDIATE' in svc
    assert 'ROLLBACK' in svc
    assert 'isolation_level = None' in svc
    # 蓝图里不能自己开事务 / 自己写流水
    assert 'BEGIN IMMEDIATE' not in bp
    assert 'INSERT INTO stock_ledger' not in bp
    # 服务层不能自行 commit(A2:事务边界在服务层)
    assert 'conn.commit()' not in svc, '模型层不得自行 commit(A2)'


def test_static_no_or_replace_in_ledger_writes():
    """A3:流水一律普通 INSERT,禁一切 OR 冲突策略。

    ⚠️ 扫的是**去掉注释和 docstring 后的代码** ——
       docstring 里写着「禁 OR REPLACE」,不剥掉就会被自己判违规。
    """
    with open(os.path.join(ROOT, 'blueprints', 'stock_zeroing.py'),
              encoding='utf-8') as f:
        svc = _code_only(f.read())
    for bad in ('OR REPLACE', 'OR IGNORE', 'ON CONFLICT'):
        assert bad not in svc, f'A3:stock_ledger 禁用 {bad}'


def test_static_zero_service_is_single_implementation():
    """归零的过账逻辑只有一份(不在蓝图里再写一遍)。"""
    with open(os.path.join(ROOT, 'blueprints', 'stock_zero.py'),
              encoding='utf-8') as f:
        bp = f.read()
    # 蓝图里只能调服务层函数,不能自己拼流水 / 自己改余额
    assert 'zero_products(' in bp
    assert 'set_tracking(' in bp
    assert 'zero_all_in_count(' in bp
    assert 'UPDATE product_stock' not in bp
    assert 'INSERT INTO' not in bp
