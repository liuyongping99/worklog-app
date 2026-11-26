# -*- coding: utf-8 -*-
"""2026-11-25 定点化收尾补丁（显式清单 + 命中数断言，一次成文件写入）。

背景：生产库 20:47 已迁为 x10000 定点 INTEGER (user_version=2)，但 tools/ 下
历史维护脚本仍按「人类数量 / REAL」直写数量列，误跑会错账；另有 2 个预存测试失败。

本补丁做 5 件事：
  1. 新增 tools/_qty_compat.py —— 维护脚本共用的双模换算单一源头
  2. tools/verify_stock_balance.py —— fail-closed 守卫升级为双模定点对账版
  3. 4 个历史脚本：_stage9_live_prep.py 真适配；_tmp_seed_stage7*.py 加拒绝守卫
  4. 修 2 个预存测试失败的根因：
     - tools/_move_cj_from_image.py 的 UPDATE product 不再写两个退役列
     - tests/test_stock_ledger_page.py 取数排序与 list_ledger() 对齐
  5. CLAUDE.md §G 同步口径

用法：
    python -X utf8 tools/_qty_finalize_patch.py --check
    python -X utf8 tools/_qty_finalize_patch.py --apply

⚠️ 只改源码，不碰任何数据库。每个文件的原有 CRLF/LF 风格保持不变。
"""
import ast
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

COMPAT_SRC = r'''# -*- coding: utf-8 -*-
"""tools/ 维护脚本共用的库存数量双模换算（2026-11-25 定点化后）。

生产库自 2026-11-25 起是 x10000 定点 INTEGER (PRAGMA user_version=2)；
迁移前备份 / 临时库仍是 REAL (user_version=0)。历史维护脚本若直接把
「人类数量」写进 INTEGER 列，读出会被 QtyRow 当成物理整数 /10000 → 错账。

统一入口：
    fixed = qty_mode(conn)                        # 模式探测 + fail-closed 类型断言
    conn.execute('... SET quantity = ?', (to_storage(qty, fixed), ...))
    human = to_human(raw, fixed)                  # 报告 / 打印用

⚠️ 一次性历史种子脚本（_tmp_seed_stage7*.py）绝不该重跑：
   guard_legacy_seed() 直接拒绝定点库，不做静默换算。
"""
import sqlite3  # noqa: F401  (调用方传入的就是 sqlite3 连接)

QTY_SCALE = 10000
QTY_SCHEMA_VERSION = 2

_QTY_COLS = {
    'product_stock': ('quantity',),
    'stock_ledger': ('quantity', 'raw_quantity', 'factor', 'balance_after'),
    'stock_count_items': ('book_quantity', 'actual_quantity'),
    'stock_postings': ('posted_qty',),
}


def qty_mode(conn):
    """返回 True = 定点整数模式；版本与列类型不一致直接抛错（fail-closed）。"""
    ver = conn.execute('PRAGMA user_version').fetchone()[0]
    want_fixed = ver >= QTY_SCHEMA_VERSION
    ints, reals = [], []
    for table, cols in _QTY_COLS.items():
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if not exists:
            continue
        info = {r[1]: (r[2] or '').upper()
                for r in conn.execute('PRAGMA table_info("%s")' % table)}
        for col in cols:
            typ = info.get(col)
            if typ == 'INTEGER':
                ints.append('%s.%s' % (table, col))
            elif typ == 'REAL':
                reals.append('%s.%s' % (table, col))
    if ints and reals:
        raise RuntimeError('数量列类型混用，拒绝执行: INTEGER=%s REAL=%s' % (ints, reals))
    if want_fixed and reals:
        raise RuntimeError('user_version=%s 声明定点账本但仍有 REAL 列: %s' % (ver, reals))
    if not want_fixed and ints:
        raise RuntimeError('数量列已是 INTEGER 但 user_version=%s 未升级: %s' % (ver, ints))
    return want_fixed


def to_storage(value, fixed):
    """人类数量 → 物理存储值。REAL 模式恒等。"""
    if value is None:
        return None
    return int(round(float(value) * QTY_SCALE)) if fixed else float(value)


def to_human(value, fixed):
    """物理存储值 → 人类数量。REAL 模式恒等。"""
    if value is None:
        return None
    return value / float(QTY_SCALE) if fixed else value


def guard_legacy_seed(conn, script_name):
    """一次性历史种子脚本：定点库一律拒绝，绝不做静默换算。"""
    if qty_mode(conn):
        raise SystemExit(
            'ABORT: %s 是阶段 7 一次性种子脚本，禁止在 x10000 定点账本上运行。\n'
            '       该脚本会重复插入 opening/inbound 流水并直写人类数量；'
            '如需造数请走生产 DAO（QTI()）。' % script_name)
    return False
'''

NEW_FILES = {
    'tools/_qty_compat.py': COMPAT_SRC,
}

# (old, new, expect_count) —— old/new 一律用 LF；脚本内部会先归一化再匹配
PATCHES = {
    'tools/verify_stock_balance.py': [
        (r'''⚠️ 容差口径:数量与余额都是 REAL,而 `支→码` 走 36.5/46/92、`件→张` 走 5818/7 这类
非整系数 → 逐笔累加与 SUM(ledger) 不严格相等(实测 300 笔入 + 300 笔红冲:
逐笔余额偏 -3.58e-12)。**一律用 1e-6 容差,禁止 `== 0`。**''',
         r'''⚠️ 双模口径(2026-11-25 定点化后):
  · REAL 库(user_version=0):数量与余额都是 REAL,`支→码` 走 36.5/46/92 这类非整系数
    → 逐笔累加与 SUM(ledger) 不严格相等(实测偏 -3.58e-12),用 **1e-6 容差**。
  · 定点库(user_version>=2):数量是 x10000 整数,**比较与累加都在物理整数上做,
    容差 0、精确相等**(CLAUDE.md §G);报告里的「人类数量」由 to_human() 换算,
    只用于显示,不参与比较。
  · 版本与实际列类型不一致(或类型混用)→ fail-closed 拒绝,绝不静默挑路径。
  · 绝不对物理整数先除 10000 再比较 —— 定点库必须整数精确。''', 1),
        (r'''· `--apply` 只做一件事:**以流水为准,重算并回写 `product_stock.quantity`**。
  缓存是派生值、流水是真值源(A1),所以这是「重建缓存」不是「改账」。''',
         r'''· `--apply` 只做一件事:**以流水为准,重算并回写 `product_stock.quantity`**,
  写回的是**物理存储值**(定点库=整数,REAL 库=float),绝不写人类数量。
  缓存是派生值、流水是真值源(A1),所以这是「重建缓存」不是「改账」。''', 1),
        (r'''    python tools/verify_stock_balance.py --apply     # 重算 product_stock 缓存(改库前请先 WAL 备份)
"""''',
         r'''    python tools/verify_stock_balance.py --apply     # 重算 product_stock 缓存(改库前请先 WAL 备份)
    python tools/verify_stock_balance.py --db <REAL备份>   # 用迁移前备份做 REAL 口径对账
"""''', 1),
        (r'''import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(ROOT, 'worklog.db')

TOL = 1e-6  # ⭐容差,禁止改成精确相等''',
         r'''import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(ROOT, 'worklog.db')

from _qty_compat import qty_mode, to_human   # noqa: E402

TOL = 1e-6   # REAL 默认；main() 按库模式改成 0（定点整数精确）
FIXED = False''', 1),
        (r'''def _connect(db_path):
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn''',
         r'''def _connect(db_path):
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    fixed = qty_mode(conn)   # fail-closed：版本/列类型不一致直接抛 RuntimeError
    return conn, fixed''', 1),
        (r'''        if abs(delta) > TOL:
            diffs.append({
                'kind': 'cache_mismatch',
                'warehouse_id': r['warehouse_id'],
                'product_id': r['product_id'],
                'label': f"{r['product_name'] or '?'} / {r['specification'] or ''}",
                'cache_qty': float(r['cache_qty']),
                'ledger_qty': float(r['ledger_qty']),
                'delta': delta,
            })''',
         r'''        if abs(delta) > TOL:
            diffs.append({
                'kind': 'cache_mismatch',
                'warehouse_id': r['warehouse_id'],
                'product_id': r['product_id'],
                'label': f"{r['product_name'] or '?'} / {r['specification'] or ''}",
                # 报告用人类数量；raw 是物理存储值，--apply 回写必须用它
                'cache_qty': to_human(float(r['cache_qty']), FIXED),
                'ledger_qty': to_human(float(r['ledger_qty']), FIXED),
                'delta': to_human(delta, FIXED),
                'ledger_qty_raw': r['ledger_qty'],
            })''', 1),
        (r'''        'ledger_qty': float(r['s']),
        'delta': float(r['s']),
    } for r in rows]''',
         r'''        'ledger_qty': to_human(float(r['s']), FIXED),
        'delta': to_human(float(r['s']), FIXED),
    } for r in rows]''', 1),
        (r'''        ba = float(ba)
        if key in prev:
            expect = prev[key] + float(r['quantity'])
            if abs(expect - ba) > TOL:
                problems.append({
                    'kind': 'chain_break',
                    'warehouse_id': r['warehouse_id'],
                    'product_id': r['product_id'],
                    'label': f"ledger id={r['id']} {r['biz_type']} {r['uniq_key']}",
                    'expect': expect,
                    'actual': ba,
                    'delta': expect - ba,
                })''',
         r'''        # 物理值原样累加：定点库 int 精确、REAL 库 float + 容差
        if key in prev:
            expect = prev[key] + r['quantity']
            if abs(expect - ba) > TOL:
                problems.append({
                    'kind': 'chain_break',
                    'warehouse_id': r['warehouse_id'],
                    'product_id': r['product_id'],
                    'label': f"ledger id={r['id']} {r['biz_type']} {r['uniq_key']}",
                    'expect': to_human(expect, FIXED),
                    'actual': to_human(ba, FIXED),
                    'delta': to_human(expect - ba, FIXED),
                })''', 1),
        (r'''def apply_cache_rebuild(conn, diffs):
    """以流水为准重算 product_stock.quantity(只改缓存,不动流水)。"""
    fixed = 0
    for d in diffs:
        if d['kind'] != 'cache_mismatch':
            continue
        conn.execute(
            'UPDATE product_stock SET quantity = ?, '
            "updated_at = datetime('now','localtime') "
            'WHERE warehouse_id = ? AND product_id = ?',
            (float(d['ledger_qty']), d['warehouse_id'], d['product_id']),
        )
        fixed += 1
    conn.commit()
    return fixed''',
         r'''def apply_cache_rebuild(conn, diffs):
    """以流水为准重算 product_stock.quantity（只改缓存,不动流水）。

    ⚠️ 写回**物理存储值**：定点库是 x10000 整数，写人类数量会造成 /10000 错账。
    """
    n = 0
    for d in diffs:
        if d['kind'] != 'cache_mismatch':
            continue
        conn.execute(
            'UPDATE product_stock SET quantity = ?, '
            "updated_at = datetime('now','localtime') "
            'WHERE warehouse_id = ? AND product_id = ?',
            (d['ledger_qty_raw'], d['warehouse_id'], d['product_id']),
        )
        n += 1
    conn.commit()
    return n''', 1),
        (r'''    conn = _connect(db_path)
    # 2026-11-25 账本已改为 x10000 定点 INTEGER (user_version=2)。
    # 本脚本的读取与 --apply 写回都按「人类数量 / REAL」口径：直接跑会读到放大
    # 1 万倍的物理整数，--apply 更会把人类数量写回 INTEGER 列造成错账。
    # 适配前一律 fail-closed —— 宁可拒绝，也不要静默改坏账本。
    _ver = conn.execute('PRAGMA user_version').fetchone()[0]
    if _ver >= 2:
        print(f'拒绝执行: 该库是 x10000 定点账本 (user_version={_ver})。')
        print('  本脚本尚未适配定点口径（读数 / --apply 写回仍是 REAL 口径）；')
        print('  请先适配 tools/verify_stock_balance.py，或用迁移前备份做 REAL 口径对账。')
        conn.close()
        return 2''',
         r'''    global TOL, FIXED
    try:
        conn, FIXED = _connect(db_path)
    except RuntimeError as e:
        print(f'拒绝执行: {e}')
        return 2
    # 定点库全程物理整数比较 → 容差 0；REAL 库沿用 1e-6。
    TOL = 0 if FIXED else 1e-6''', 1),
        (r'''    print(f'库存余额对账: {db_path}')
    print(f'容差: {TOL}  (REAL 累加必然有微小漂移,禁止 == 0)')''',
         r'''    print(f'库存余额对账: {db_path}')
    print('模式: ' + ('定点 x10000 整数（物理值比较,容差 0）' if FIXED
                     else 'REAL（累加有微小漂移,容差 1e-6）'))
    print(f'容差: {TOL}')''', 1),
        (r'''            print(f'--apply: 已按流水重算 {fixed} 行 product_stock.quantity')''',
         r'''            print(f'--apply: 已按流水重算 {fixed} 行 product_stock.quantity'
                  + ('（写回物理整数）' if FIXED else ''))''', 1),
    ],

    'tools/_stage9_live_prep.py': [
        (r'''    conn = sqlite3.connect(str(LIVE_DB))
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None
    try:''',
         r'''    conn = sqlite3.connect(str(LIVE_DB))
    conn.row_factory = sqlite3.Row
    conn.isolation_level = None
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _qty_compat import qty_mode, to_storage
    fixed = qty_mode(conn)
    try:''', 1),
        (r'''            qty = 50.0 if idx == 1 else 1.0
            conn.execute(
                'INSERT INTO product_stock (warehouse_id, product_id, quantity, is_tracking) '
                'VALUES (1, ?, ?, 1) '
                'ON CONFLICT(warehouse_id, product_id) DO UPDATE SET quantity = ?, is_tracking = 1',
                (pid, qty, qty))
            print(f'  灌库存 pid={pid} {p["product_name"]}|{p["specification"]} qty={qty} tracking=1')''',
         r'''            qty = 50.0 if idx == 1 else 1.0
            stored = to_storage(qty, fixed)
            conn.execute(
                'INSERT INTO product_stock (warehouse_id, product_id, quantity, is_tracking) '
                'VALUES (1, ?, ?, 1) '
                'ON CONFLICT(warehouse_id, product_id) DO UPDATE SET quantity = ?, is_tracking = 1',
                (pid, stored, stored))
            print(f'  灌库存 pid={pid} {p["product_name"]}|{p["specification"]} qty={qty} tracking=1'
                  + (f' (物理 {stored})' if fixed else ''))''', 1),
    ],

    'tools/_tmp_seed_stage7.py': [
        (r'''import os
import sqlite3
import uuid
''', r'''import os
import sqlite3
import sys
import uuid
''', 1),
        (r'''conn.row_factory = sqlite3.Row
try:''',
         r'''conn.row_factory = sqlite3.Row
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _qty_compat import guard_legacy_seed
guard_legacy_seed(conn, __file__)
try:''', 1),
    ],
    'tools/_tmp_seed_stage7b.py': [
        (r'''import os
import sqlite3
import uuid
''', r'''import os
import sqlite3
import sys
import uuid
''', 1),
        (r'''conn.row_factory = sqlite3.Row
try:''',
         r'''conn.row_factory = sqlite3.Row
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _qty_compat import guard_legacy_seed
guard_legacy_seed(conn, __file__)
try:''', 1),
    ],
    'tools/_tmp_seed_stage7c.py': [
        (r'''import os
import sqlite3
import uuid
''', r'''import os
import sqlite3
import sys
import uuid
''', 1),
        (r'''conn.row_factory = sqlite3.Row
try:''',
         r'''conn.row_factory = sqlite3.Row
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _qty_compat import guard_legacy_seed
guard_legacy_seed(conn, __file__)
try:''', 1),
    ],

    'tools/_move_cj_from_image.py': [
        (r'''UPDATE_SQL = ('UPDATE product SET category_id=?, product_name=?, specification=?, '
              'model=?, base_unit=?, aux_unit=?, stock_quantity=?, aux_quantity=? '
              'WHERE product_id=? AND product_code=? AND category_id=?')''',
         r'''UPDATE_SQL = ('UPDATE product SET category_id=?, product_name=?, specification=?, '
              'model=?, base_unit=?, aux_unit=? '
              'WHERE product_id=? AND product_code=? AND category_id=?')''', 1),
        (r'''def values(r):
    row, code, name, spec, model, base, aux, stock, auxq, pid = r
    return (DST_CATEGORY_ID, name, spec, model, base, aux, stock, auxq,
            pid, code, SRC_CATEGORY_ID)''',
         r'''def values(r):
    row, code, name, spec, model, base, aux, _stock, _auxq, pid = r
    return (DST_CATEGORY_ID, name, spec, model, base, aux,
            pid, code, SRC_CATEGORY_ID)''', 1),
        (r'''for r in v.execute('SELECT product_id, product_code, product_name, specification, '
                   'model, base_unit, aux_unit, stock_quantity, aux_quantity '
                   'FROM product WHERE category_id=182 ORDER BY product_code'):''',
         r'''for r in v.execute('SELECT product_id, product_code, product_name, specification, '
                   'model, base_unit, aux_unit '
                   'FROM product WHERE category_id=182 ORDER BY product_code'):''', 1),
    ],

    'tests/test_stock_ledger_page.py': [
        (r'''        return conn.execute(
            'SELECT l.*, p.product_name FROM stock_ledger l '
            'LEFT JOIN product p ON p.product_id = l.product_id '
            'ORDER BY l.id DESC LIMIT 1').fetchone()''',
         r'''        # 与 list_ledger() 同口径：页面按 occurred_at DESC, id DESC 排序且默认
        # 只显示第一页 50 条。若取「id 最大」而业务日期较旧，会被分页截掉 → 假失败。
        return conn.execute(
            'SELECT l.*, p.product_name FROM stock_ledger l '
            'LEFT JOIN product p ON p.product_id = l.product_id '
            'ORDER BY l.occurred_at DESC, l.id DESC LIMIT 1').fetchone()''', 1),
    ],

    'tests/test_stock_product_retire.py': [
        (r'''# 扫描时跳过的文件：改造器自身（源码里当然有这两个词）、临时调查脚本
SCAN_SKIP = {
    '_retire_product_qty_fields_stage8.py',
}''',
         r'''# 扫描时跳过的文件：改造器自身（源码里当然有这两个词）、临时调查脚本
SCAN_SKIP = {
    '_retire_product_qty_fields_stage8.py',
    # 定点化收尾补丁：源码里存着「待替换的旧 SQL 文本」作为字符串常量，
    # 本身不执行任何 SQL；属改造器自身，跳过理由同上。其余 tools/ 仍全量扫描。
    '_qty_finalize_patch.py',
}''', 1),
    ],

    'CLAUDE.md': [
        (r'''- **A1 口径更新**：定点模式 `balance_after` 是**整数精确累加、容差 0**；上文「余额比较一律容差 `1e-6`」只适用于 REAL 模式。`tools/verify_stock_balance.py` 尚未适配定点口径，已加 fail-closed 拒绝（`--apply` 误跑会把人类数量写回 INTEGER 列造成错账）；要用 REAL 口径对账就指向迁移前备份。''',
         r'''- **A1 口径更新**：定点模式 `balance_after` 是**整数精确累加、容差 0**；上文「余额比较一律容差 `1e-6`」只适用于 REAL 模式。`tools/verify_stock_balance.py` 已做双模适配：比较/累加在**物理整数**上做（容差 0），报告用 `to_human()` 显示人类数量，`--apply` 回写物理存储值；REAL 库行为不变，版本与列类型不一致仍 fail-closed。''', 1),
        (r'''- ⚠️ `tools/` 下 `_stage9_live_prep.py`、`_tmp_seed_stage7*.py` 等历史脚本直接写数量列，**落库后禁止直接跑**，需先按 `QTI()` 口径适配。''',
         r'''- **维护脚本双模**（21:10 收尾）：`tools/_qty_compat.py` 是共用单一源头（`qty_mode` / `to_storage` / `to_human` / `guard_legacy_seed`）。`_stage9_live_prep.py` 已按 `to_storage()` 适配；`_tmp_seed_stage7*.py` 是一次性种子脚本，加 `guard_legacy_seed()` **直接拒绝定点库**、不做静默换算；`_gen_stock_state_machine.py` 只在文档字符串里提到表名、无写库语句，无需改。''', 1),
    ],
}


def read_normalized(path):
    with open(path, 'rb') as f:
        raw = f.read()
    crlf = b'\r\n' in raw
    text = raw.decode('utf-8').replace('\r\n', '\n')
    return text, crlf


def write_preserved(path, text, crlf):
    out = text.replace('\n', '\r\n') if crlf else text
    with open(path, 'wb') as f:
        f.write(out.encode('utf-8'))


def main():
    apply = '--apply' in sys.argv
    print('MODE:', 'APPLY' if apply else 'CHECK')
    ok = True
    results = {}
    for rel, patches in PATCHES.items():
        path = os.path.join(ROOT, rel)
        text, crlf = read_normalized(path)
        states = []
        for old, new, expect in patches:
            n = text.count(old)
            already = (n == 0 and text.count(new) >= expect)
            state = 'OK' if n == expect else ('ALREADY' if already else 'MISS')
            states.append((state, n, expect))
            if state == 'MISS':
                ok = False
        results[rel] = (text, crlf, patches, states)
        print('  %-42s %s' % (rel, ' '.join('%s(%d/%d)' % s for s in states)))

    for rel, src in NEW_FILES.items():
        path = os.path.join(ROOT, rel)
        exists = os.path.exists(path)
        print('  %-42s NEW %s' % (rel, 'ALREADY-EXISTS' if exists else 'ready'))
        if exists:
            cur, _ = read_normalized(path)
            if cur.strip() != src.strip():
                print('    ⚠️ 已存在但内容不同，拒绝覆盖')
                ok = False

    # 语法预检（改动后的 .py）
    if apply and ok:
        for rel, (text, crlf, patches, states) in results.items():
            new_text = text
            for (old, new, _), (state, _, _) in zip(patches, states):
                if state == 'OK':
                    new_text = new_text.replace(old, new)
            if rel.endswith('.py'):
                try:
                    ast.parse(new_text)
                except SyntaxError as e:
                    print('  SYNTAX ERROR %s: %s' % (rel, e))
                    ok = False
        for rel, src in NEW_FILES.items():
            try:
                ast.parse(src)
            except SyntaxError as e:
                print('  SYNTAX ERROR %s: %s' % (rel, e))
                ok = False

    print('CHECK:', 'PASS' if ok else 'FAIL')
    if not ok or not apply:
        return 0 if ok else 1

    for rel, (text, crlf, patches, states) in results.items():
        new_text = text
        for (old, new, _), (state, _, _) in zip(patches, states):
            if state == 'OK':
                new_text = new_text.replace(old, new)
        write_preserved(os.path.join(ROOT, rel), new_text, crlf)
        print('  WROTE', rel)
    for rel, src in NEW_FILES.items():
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            write_preserved(path, src, True)   # 新文件按项目约定用 CRLF
            print('  CREATED', rel)
    print('APPLY: DONE')
    return 0


if __name__ == '__main__':
    sys.exit(main())
