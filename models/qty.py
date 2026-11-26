"""库存数量口径：REAL <-> x10000 定点 INTEGER 的**唯一换算源头**。

背景
----
库存账本 4 张表 8 列历史上是 REAL。定点化后物理存整数（最小单位 1/10000），
但 API / 模板 / 业务层仍然使用「人类数量」（如 712.7、-182.5）。

用法
----
* 读：SQL 里把目标列写成 ``QT(col) AS col``；
* 写：SQL 里把值写成 ``QTI(?)``（或在 Python 侧用 :func:`to_i`）；
* 聚合：``SUM(QT(quantity))``、``ABS(QT(a) - QT(b))``，先回到人类数量域再运算；
* 模式由 ``PRAGMA user_version`` **显式**决定，迁移脚本在事务最后一步写入版本号；
* REAL 模式下 QT / QTI 恒等，改造期间线上行为零变化。

硬规则
------
1. fail-closed：``user_version`` 与实际列类型不一致（或列类型混用）直接抛 RuntimeError，
   绝不静默挑一条路径，也不做任何隐式回退。
2. 触发器只做守卫、不承载业务计算 —— 换算全部落在 SQL / Python 边界。
3. 写入超过 4 位小数的数量按 ROUND_HALF_UP 量化到 4 位（与显示层 qty filter 同口径）；
   定点系统不保留 4 位以下精度，这是 x10000 的既定语义，不是回退。
"""

import sqlite3
from decimal import Decimal, ROUND_HALF_UP

QTY_SCALE = 10000
QTY_SCHEMA_VERSION = 2          # >=2 表示账本已是 x10000 定点整数
_QTY_STEP = Decimal('0.0001')

# 只有这 4 张表 8 列参与定点化。其它同名 quantity 一律不动：
#   shipping_records / inbound_records / loading_order_records 的 quantity 是 TEXT 原文；
#   product.stock_quantity / aux_quantity 是已退役的期初数；
#   task_items.quantity 与账本无关；
#   stock_counts.total_items 等是统计行数；
#   stock_posting_skips.raw_quantity 是 TEXT 原始录入串。
QTY_COLUMNS = {
    'stock_count_items': ('book_quantity', 'actual_quantity'),
    'product_stock': ('quantity',),
    'stock_ledger': ('quantity', 'raw_quantity', 'factor', 'balance_after'),
    'stock_postings': ('posted_qty',),
}

# 行对象自动换算的列名集合。判定条件是「值为 int」：
# REAL 库有 REAL affinity，读出来一律 float，天然不触发；
# 定点库读出来是 integer，才除以 QTY_SCALE。
# TEXT 原文列（三页明细 quantity、skips.raw_quantity）值是 str，也不触发。
QTY_VALUE_COLUMNS = frozenset(
    col for cols in QTY_COLUMNS.values() for col in cols
)


def to_i(value):
    """人类数量 -> 定点整数（写入边界）。None 透传。"""
    if value is None:
        return None
    d = Decimal(str(value)).quantize(_QTY_STEP, rounding=ROUND_HALF_UP)
    return int(d * QTY_SCALE)


def to_q(value):
    """定点整数 -> 人类数量（读取边界）。None 透传。"""
    if value is None:
        return None
    return float(value) / QTY_SCALE


class QtyRow(sqlite3.Row):
    """库存数量读取边界：`SELECT *` / `l.quantity` / `i.*` 等无需逐处改 SQL。

    只在值为 int（定点库）且列名属于 :data:`QTY_VALUE_COLUMNS` 时除以 QTY_SCALE；
    REAL 库的值是 float、TEXT 原文列是 str，都不触发 —— 这就是 REAL 模式零变化的原因。
    ``dict(row)`` / ``row['col']`` 都会走这里（已实测）。
    """
    def __getitem__(self, key):
        value = super().__getitem__(key)
        # 数字下标（row[3]）也是常见读法，按 cursor description 还原列名，
        # 否则会绕过换算拿到放大 SCALE 倍的物理整数。
        if isinstance(key, int) and not isinstance(key, bool):
            try:
                key = self.keys()[key]
            except (IndexError, TypeError):
                return value
        if isinstance(key, str) and key in QTY_VALUE_COLUMNS and type(value) is int:
            return value / QTY_SCALE
        return value

    def __iter__(self):
        # list(row) / tuple(row) / `for v in row` 走的是迭代协议，不经过
        # __getitem__；这里显式按列下标取值，避免绕过换算拿到物理整数。
        # dict(row) 仍走 sqlite3.Row 的 mapping 协议（keys + __getitem__），不受影响。
        for i in range(len(self.keys())):
            yield self[i]


def detect_mode(conn):
    """返回 True = 定点整数模式。附带 fail-closed 断言。

    表全部不存在时（init_db 建表之前）放行，按 REAL 模式处理。
    """
    version = conn.execute('PRAGMA user_version').fetchone()[0]
    want_fixed = version >= QTY_SCHEMA_VERSION

    seen = []
    for tbl, cols in QTY_COLUMNS.items():
        info = {r['name']: (r['type'] or '').upper()
                for r in conn.execute(f'PRAGMA table_info("{tbl}")')}
        for col in cols:
            if col in info:
                seen.append((f'{tbl}.{col}', info[col]))

    if not seen:
        return False                      # 初始化前，尚无库存表

    # 歧义守卫：同名列若出现在非白名单表且是 INTEGER，QtyRow 会把它误当库存数量。
    # 生产库已核实只有 4 张目标表是数值列；三页明细 quantity 是 TEXT、
    # task_items.quantity 是 REAL(空表)、skips.raw_quantity 是 TEXT，均不触发。
    for trow in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        tbl = trow['name']
        if tbl in QTY_COLUMNS:
            continue
        for info in conn.execute(f'PRAGMA table_info("{tbl}")'):
            if (info['name'] in QTY_VALUE_COLUMNS
                    and (info['type'] or '').upper() == 'INTEGER'):
                raise RuntimeError(
                    f'非库存表 {tbl}.{info["name"]} 是 INTEGER，会被数量换算误伤，拒绝启动')

    int_cols = [n for n, t in seen if t == 'INTEGER']
    real_cols = [n for n, t in seen if t == 'REAL']
    other = [(n, t) for n, t in seen if t not in ('INTEGER', 'REAL')]

    if other:
        raise RuntimeError(f'库存数量列出现非 REAL/INTEGER 类型: {other}')
    if int_cols and real_cols:
        raise RuntimeError(
            '库存数量列类型混用（部分 INTEGER 部分 REAL），拒绝启动: '
            f'INTEGER={int_cols} REAL={real_cols}')
    if want_fixed and real_cols:
        raise RuntimeError(
            f'user_version={version} 声明为定点账本，但仍有 REAL 列: {real_cols}')
    if not want_fixed and int_cols:
        raise RuntimeError(
            f'账本列已是 INTEGER 但 user_version={version} 未升级，拒绝启动: {int_cols}')
    return want_fixed


_MODE_CACHE = {}


def register_qty_functions(conn, db_path=None):
    """给连接注册 QT / QTI，返回是否处于定点模式。REAL 模式下两者恒等。

    schema 断言按 DB_PATH 缓存（一个进程只连一个库）；迁移必须停服执行，
    重启后缓存自然清空。db_path=None 时不缓存，供内存库演练使用。
    """
    if db_path is None:
        fixed = detect_mode(conn)
    else:
        if db_path not in _MODE_CACHE:
            _MODE_CACHE[db_path] = detect_mode(conn)
        fixed = _MODE_CACHE[db_path]

    def QT(v):
        if v is None:
            return None
        return (float(v) / QTY_SCALE) if fixed else v

    def QTI(v):
        if v is None:
            return None
        return to_i(v) if fixed else v

    conn.create_function('QT', 1, QT, deterministic=True)
    conn.create_function('QTI', 1, QTI, deterministic=True)
    return fixed
