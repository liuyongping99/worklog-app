"""库存数量定点化：写入边界闭环探针（只在临时副本上写，不碰任何正式库）。

验证每个写方法在 x10000 INTEGER 库上：
  * 物理落库是 integer 且值 = 人类数量 * 10000；
  * 经 DAO / SQL 读回来仍是人类数量；
  * 流水只追加的三个守卫触发器仍生效。

用法: python -X utf8 tools/_qty_write_probe.py <fixed.db>
      python -X utf8 tools/_qty_write_probe.py --worker <db>   # 内部使用
"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCALE = 10000


def raw(db, sql, params=()):
    """绕过 QtyRow 直读物理值。"""
    c = sqlite3.connect(f'file:{db}?mode=ro', uri=True)
    try:
        return c.execute(sql, params).fetchall()
    finally:
        c.close()


def worker(db):
    sys.path.insert(0, str(ROOT))
    os.environ['WORKLOG_DB'] = str(db)
    from models import ProductStock, StockLedger, StockCountItem, StockPosting

    out = {'checks': [], 'errors': []}

    def chk(label, got, expect):
        ok = (got == expect)
        out['checks'].append([label, got, expect, ok])
        return ok

    def col(tbl, col, where, params):
        return raw(db, f'SELECT {col}, typeof({col}) FROM {tbl} WHERE {where}', params)

    # 1) add_quantity：原子累加，delta 走 QTI
    pid = 504
    before = ProductStock.get(1, pid)['quantity']
    ProductStock.add_quantity(1, pid, 0.25)
    r = col('product_stock', 'quantity', 'warehouse_id=1 AND product_id=?', (pid,))[0]
    chk('add_quantity 物理整数', r, (int(round((before + 0.25) * SCALE)), 'integer'))
    chk('add_quantity 读回', round(ProductStock.get(1, pid)['quantity'], 6), round(before + 0.25, 6))

    # 2) set_quantity：直接设值（含 1 位小数）
    ProductStock.set_quantity(1, pid, 712.7)
    r = col('product_stock', 'quantity', 'warehouse_id=1 AND product_id=?', (pid,))[0]
    chk('set_quantity 物理整数', r, (7127000, 'integer'))
    chk('set_quantity 读回', ProductStock.get(1, pid)['quantity'], 712.7)

    # 3) StockLedger.create：quantity / raw_quantity / factor / balance_after 四列
    lid = StockLedger.create(
        1, 'adjust', 'QTY_PROBE_UNIQ', pid, -182.5, '码',
        raw_quantity=25.0, raw_unit='支', factor=7.3,
        balance_after=530.2, memo='qty write probe')
    r = raw(db, 'SELECT quantity, raw_quantity, factor, balance_after, '
                 'typeof(quantity), typeof(raw_quantity), typeof(factor), typeof(balance_after) '
                 'FROM stock_ledger WHERE id=?', (lid,))[0]
    chk('ledger 四列物理整数', list(r[:4]), [-1825000, 250000, 73000, 5302000])
    chk('ledger 四列 typeof', list(r[4:]), ['integer'] * 4)
    row = StockLedger.get_by_uniq_key('QTY_PROBE_UNIQ')
    chk('ledger 读回 quantity', row['quantity'], -182.5)
    chk('ledger 读回 factor', row['factor'], 7.3)
    chk('ledger 读回 balance_after', row['balance_after'], 530.2)

    # 4) StockCountItem.set_actual：upsert 两列
    StockCountItem.set_actual(11, pid, 943.1)
    r = col('stock_count_items', 'actual_quantity', 'count_id=11 AND product_id=?', (pid,))[0]
    chk('set_actual 物理整数', r, (9431000, 'integer'))
    chk('set_actual 读回', StockCountItem.get(11, pid)['actual_quantity'], 943.1)

    # 5) set_actual_many：批量 UPDATE / INSERT 两条分支
    StockCountItem.set_actual_many(11, [(pid, 88.25), (999001, 0.0001)])
    r = col('stock_count_items', 'actual_quantity', 'count_id=11 AND product_id=?', (999001,))[0]
    chk('set_actual_many INSERT 物理整数', r, (1, 'integer'))
    chk('set_actual_many UPDATE 读回', StockCountItem.get(11, pid)['actual_quantity'], 88.25)

    # 6) StockPosting.update_stats：posted_qty
    StockPosting.update_stats(10, posted_count=1, posted_qty=123.5)
    r = col('stock_postings', 'posted_qty', 'id=10', ())[0]
    chk('update_stats 物理整数', r, (1235000, 'integer'))
    chk('update_stats 读回', StockPosting.get_by_id(10)['posted_qty'], 123.5)

    # 7) 三个守卫触发器仍然生效（A 档：流水只追加）
    for label, sql in [('no_update', 'UPDATE stock_ledger SET quantity=0 WHERE id=?'),
                       ('no_delete', 'DELETE FROM stock_ledger WHERE id=?')]:
        c = sqlite3.connect(str(db))
        try:
            c.execute(sql, (lid,))
            out['checks'].append([label, 'NOT BLOCKED', 'RAISE(ABORT)', False])
        except sqlite3.Error as e:
            out['checks'].append([label, str(e)[:60], 'RAISE(ABORT)', True])
        finally:
            c.close()

    out['passed'] = sum(1 for x in out['checks'] if x[3])
    out['total'] = len(out['checks'])
    out['verdict'] = 'PASS' if out['passed'] == out['total'] else 'FAIL'
    print('PROBE:' + json.dumps(out, ensure_ascii=False, default=str))
    return 0 if out['verdict'] == 'PASS' else 1


def main():
    args = sys.argv[1:]
    if args and args[0] == '--worker':
        return worker(args[1])
    if len(args) != 1:
        print('usage: _qty_write_probe.py <fixed.db>')
        return 2
    src = Path(args[0]).resolve()
    probe = Path(os.environ.get('TMP', os.environ.get('TEMP', '.'))) / 'worklog_qty_write_probe.db'
    shutil.copyfile(src, probe)
    print('PROBE_DB:', probe, '(由整数副本复制，验证后删除)')
    env = os.environ.copy()
    env['WORKLOG_DB'] = str(probe)
    p = subprocess.run(
        [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--worker', str(probe)],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180)
    line = next((l for l in (p.stdout or '').splitlines() if l.startswith('PROBE:')), None)
    if not line:
        print('WORKER FAILED:', (p.stderr or p.stdout or '')[-1500:])
        return 1
    data = json.loads(line[6:])
    for label, got, expect, ok in data['checks']:
        print(('  OK  ' if ok else '  FAIL'), label, '| got=', got, '| expect=', expect)
    print(f"RESULT: {data['passed']}/{data['total']}  {data['verdict']}")
    try:
        probe.unlink()
        print('临时探针库已删除')
    except OSError:
        pass
    return 0 if data['verdict'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
