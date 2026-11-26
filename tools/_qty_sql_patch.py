"""库存数量定点化：SQL 边界补丁（显式清单 + 命中次数断言）。

背景
----
物理列改成 x10000 INTEGER 后，读取边界由 models/_db.py 的 QtyRow 自动 /10000，
写入边界与聚合必须在 SQL 里显式 QTI() / QT()。REAL 模式下这两个函数恒等，
所以本补丁在迁移前落地不会改变线上行为。

用法
----
    python tools/_qty_sql_patch.py --check   # 只检查清单命中数，不写文件
    python tools/_qty_sql_patch.py --apply  # 应用补丁（保持原 CRLF/LF 风格）

清单里每条都是 (说明, 原文, 新文, 期望命中数)。命中数不符直接中止，
绝不做"能改几处改几处"的模糊替换。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / 'models' / 'inventory.py'

PATCHES = [
    ('add_quantity 原子累加：delta 走写边界',
     "'UPDATE product_stock SET quantity = quantity + ?, '",
     "'UPDATE product_stock SET quantity = quantity + QTI(?), '", 1),

    ('set_quantity 直接设值',
     "'UPDATE product_stock SET quantity = ?, '",
     "'UPDATE product_stock SET quantity = QTI(?), '", 1),

    ('display_quantity 派生列（列名不在 QtyRow 集合里，必须显式 QT）',
     'THEN COALESCE(ps.quantity, 0) ELSE 0 END AS display_quantity,',
     'THEN QT(COALESCE(ps.quantity, 0)) ELSE 0 END AS display_quantity,', 1),

    ('StockLedger.create 四列写入 quantity/raw_quantity/factor/balance_after',
     """            '''INSERT INTO stock_ledger
               (warehouse_id, biz_type, uniq_key, order_pk, record_id, product_id,
                quantity, unit, raw_quantity, raw_unit, factor, is_reversal,
                posting_id, operator_id, memo, occurred_at, balance_after,
                unit_cost, amount, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',""",
     """            '''INSERT INTO stock_ledger
               (warehouse_id, biz_type, uniq_key, order_pk, record_id, product_id,
                quantity, unit, raw_quantity, raw_unit, factor, is_reversal,
                posting_id, operator_id, memo, occurred_at, balance_after,
                unit_cost, amount, created_at)
               VALUES (?, ?, ?, ?, ?, ?, QTI(?), ?, QTI(?), ?, QTI(?), ?, ?, ?, ?, ?, QTI(?), ?, ?, ?)''',""", 1),

    ('sum_by_product 聚合回到人类数量域',
     "'SELECT COALESCE(SUM(quantity), 0) s FROM stock_ledger WHERE warehouse_id = ? AND product_id = ?',",
     "'SELECT COALESCE(SUM(QT(quantity)), 0) s FROM stock_ledger WHERE warehouse_id = ? AND product_id = ?',", 1),

    ('sum_by_warehouse 聚合回到人类数量域',
     "'SELECT product_id, COALESCE(SUM(quantity), 0) s FROM stock_ledger '",
     "'SELECT product_id, COALESCE(SUM(QT(quantity)), 0) s FROM stock_ledger '", 1),

    ('StockPosting.update_stats 写 posted_qty',
     "sets.append('posted_qty = ?')",
     "sets.append('posted_qty = QTI(?)')", 1),

    ('bulk_create / bulk_create_with_snapshot 写 book_quantity（两处同串）',
     "'(count_id, product_id, book_quantity, actual_quantity) VALUES (?, ?, ?, NULL)',",
     "'(count_id, product_id, book_quantity, actual_quantity) VALUES (?, ?, QTI(?), NULL)',", 2),

    ('set_actual upsert 写 book_quantity / actual_quantity',
     """               (count_id, product_id, book_quantity, actual_quantity, counted_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(count_id, product_id) DO UPDATE SET""",
     """               (count_id, product_id, book_quantity, actual_quantity, counted_at)
               VALUES (?, ?, QTI(?), QTI(?), ?)
               ON CONFLICT(count_id, product_id) DO UPDATE SET""", 1),

    ('set_actual_many 批量 UPDATE actual_quantity',
     "'UPDATE stock_count_items SET actual_quantity = ?, counted_at = ? '",
     "'UPDATE stock_count_items SET actual_quantity = QTI(?), counted_at = ? '", 1),

    ('set_actual_many 批量 INSERT book_quantity / actual_quantity',
     """                'INSERT INTO stock_count_items '
                '(count_id, product_id, book_quantity, actual_quantity, counted_at) '
                'VALUES (?, ?, ?, ?, ?)', inserts)""",
     """                'INSERT INTO stock_count_items '
                '(count_id, product_id, book_quantity, actual_quantity, counted_at) '
                'VALUES (?, ?, QTI(?), QTI(?), ?)', inserts)""", 1),
]


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else '--check'
    if mode not in ('--check', '--apply'):
        raise SystemExit('usage: _qty_sql_patch.py --check|--apply')

    raw = TARGET.read_bytes()
    crlf = raw.count(b'\r\n')
    lf_only = raw.count(b'\n') - crlf
    text = raw.decode('utf-8').replace('\r\n', '\n')

    print(f'TARGET: {TARGET}  CRLF={crlf} LF-only={lf_only}')
    failed = []
    for label, old, new, expected in PATCHES:
        n = text.count(old)
        already = text.count(new)
        status = 'OK' if n == expected else 'FAIL'
        if n != expected:
            failed.append((label, n, expected, already))
        print(f'  [{status}] {label}: found={n} expect={expected} already_patched={already}')
    if failed:
        print('ABORT: 命中数不符，未写任何文件。', failed)
        return 1
    print(f'CHECK PASS: {len(PATCHES)} 条清单全部命中。')
    if mode == '--check':
        return 0

    for _, old, new, _ in PATCHES:
        text = text.replace(old, new)
    out = text.replace('\n', '\r\n') if crlf and not lf_only else text
    TARGET.write_bytes(out.encode('utf-8'))
    after = TARGET.read_bytes()
    print(f'APPLIED: CRLF={after.count(b"\\r\\n")} LF-only={after.count(b"\\n") - after.count(b"\\r\\n")}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
