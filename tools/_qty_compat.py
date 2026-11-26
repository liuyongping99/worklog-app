# -*- coding: utf-8 -*-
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
