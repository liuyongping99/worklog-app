"""库存数量定点化：REAL 库 vs x10000 INTEGER 库 双模逐值对比。

用途
----
落库前证明「代码侧改造后，两种物理存储对上层呈现完全一致」。
每个库都在**独立子进程**里加载真实 app（WORKLOG_DB 在 import 前生效），
采集 DAO / 页面 / API / CSV 的数值快照，主进程递归逐值比较。

用法
----
    python -X utf8 tools/_qty_dual_mode_verify.py --real <REAL.db> --fixed <FIXED.db>
    python -X utf8 tools/_qty_dual_mode_verify.py --worker <db>   # 内部使用

REAL 库必须 user_version=0 + 列为 REAL；FIXED 库必须 user_version=2 + 列为 INTEGER。
两个库应同源（一份是另一份迁移而来），否则数值本来就该不同。
"""
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _num(v):
    """把 Row / Decimal / 数字统一成可比较的 float 或原值。"""
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            return float(v)
        except ValueError:
            return v
    return str(v)


def worker():
    """子进程：加载真实 app，采集快照并打印 SNAP:<json>。"""
    # 以脚本路径启动时 sys.path[0] 是 tools/，不含项目根
    sys.path.insert(0, str(ROOT))
    from app import app
    from models import (ProductStock, StockLedger, StockCountItem,
                        StockPosting, StockCount)
    from models._db import get_db

    snap = {}
    c = get_db()
    snap['db'] = {
        'user_version': c.execute('PRAGMA user_version').fetchone()[0],
        'row_factory': c.row_factory.__name__,
        'ledger_quantity_typeof': c.execute(
            'SELECT typeof(quantity) FROM stock_ledger LIMIT 1').fetchone()[0],
    }
    sid = c.execute('SELECT id FROM staff WHERE is_active=1 ORDER BY id LIMIT 1').fetchone()[0]
    c.close()

    # ── DAO ──────────────────────────────────────────────
    rows = ProductStock.list_stock_view(1, limit=8)
    snap['dao_list_stock_view'] = [
        [r['product_id'], _num(r['quantity']), _num(r['display_quantity'])] for r in rows]
    snap['dao_stock_map'] = sorted(
        [[k, _num(v['quantity']), v['is_tracking']]
         for k, v in ProductStock.stock_map(1).items()])
    snap['dao_sum_by_warehouse'] = sorted(
        [[k, _num(v)] for k, v in StockLedger.sum_by_warehouse(1).items()])
    snap['dao_sum_by_product_504'] = _num(StockLedger.sum_by_product(1, 504))
    snap['dao_ledger_by_product'] = [
        [r['id'], _num(r['quantity']), _num(r['raw_quantity']),
         _num(r['factor']), _num(r['balance_after'])]
        for r in StockLedger.list_by_product(1, 504, limit=5)]
    snap['dao_count_items_11'] = [
        [r['product_id'], _num(r['book_quantity']), _num(r['actual_quantity'])]
        for r in StockCountItem.list_by_count(11)]
    for label, as_of in [('early', '2020-01-01 00:00:00'), ('late', '2099-01-01 00:00:00')]:
        sp = StockLedger.split_by_as_of(1, 504, as_of)
        snap['dao_split_' + label] = [
            _num(sp['base_qty']), _num(sp['period_qty']),
            [[_num(r['quantity']), _num(r['raw_quantity'])] for r in sp['period_rows']]]
    snap['dao_postings_recent'] = [
        [r['id'], _num(r['posted_qty'])] for r in StockPosting.list_recent(limit=5)]

    # ── HTTP ─────────────────────────────────────────────
    with app.test_client() as cl:
        cl.post('/login', data={'staff_id': sid})
        h = cl.get('/stock-count/11').get_data(as_text=True)
        snap['page_count11_num'] = [
            re.sub(r'\s+', ' ', m.group(1)).strip()
            for m in re.finditer(r'<td class="num"[^>]*>(.*?)</td>', h, re.S)]
        snap['page_count11_diff'] = [
            re.sub(r'\s+', ' ', m.group(1)).strip()
            for m in re.finditer(r'<td class="num stkcs-diff"[^>]*>(.*?)</td>', h, re.S)]
        snap['page_count11_no_exp'] = not re.search(r'\de[+-]\d\d', h)

        h = cl.get('/stock-ledger').get_data(as_text=True)
        snap['page_ledger_num'] = [
            re.sub(r'\s+', ' ', m.group(1)).strip()
            for m in re.finditer(r'<td class="num[^>]*>(.*?)</td>', h, re.S)][:12]

        r = cl.get('/api/v1/stock?limit=8')
        try:
            data = r.get_json() or {}
            snap['api_stock'] = [
                [x.get('product_id'), _num(x.get('quantity')),
                 _num(x.get('display_quantity')), _num(x.get('internal_total'))]
                for x in (data.get('rows') or [])[:8]]
        except Exception as e:
            snap['api_stock_err'] = str(e)

        r = cl.get('/api/v1/stock/counts/11')
        try:
            d = r.get_json() or {}
            items = (d.get('count') or {}).get('items') or d.get('items') or []
            snap['api_count11'] = [
                [x.get('product_id'), _num(x.get('book_quantity')),
                 _num(x.get('actual_quantity')), _num(x.get('diff'))] for x in items]
        except Exception as e:
            snap['api_count11_err'] = str(e)

        for label, url in [('csv_stock', '/api/v1/stock/export.csv'),
                           ('csv_count', '/api/v1/stock/counts/11/export.csv')]:
            rr = cl.get(url)
            txt = rr.get_data(as_text=True)
            snap[label] = txt.splitlines()[:5]

    print('SNAP:' + json.dumps(snap, ensure_ascii=False, default=str))
    return 0


def _diff(a, b, path=''):
    """递归比较：数值用 1e-6 容差，其余严格相等。"""
    out = []
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f'{path}.{k}: key missing (real={k in a}, fixed={k in b})')
            else:
                out.extend(_diff(a[k], b[k], f'{path}.{k}'))
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f'{path}: len real={len(a)} fixed={len(b)}')
        for i, (x, y) in enumerate(zip(a, b)):
            out.extend(_diff(x, y, f'{path}[{i}]'))
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) \
            and not isinstance(a, bool) and not isinstance(b, bool):
        if not math.isclose(float(a), float(b), rel_tol=0, abs_tol=1e-6):
            out.append(f'{path}: real={a} fixed={b}')
    elif a != b:
        out.append(f'{path}: real={a!r} fixed={b!r}')
    return out


def run_worker(db):
    env = os.environ.copy()
    env['WORKLOG_DB'] = str(db)
    p = subprocess.run(
        [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--worker', str(db)],
        cwd=str(ROOT), env=env, capture_output=True, text=True,
        encoding='utf-8', errors='replace', timeout=180)
    for line in (p.stdout or '').splitlines():
        if line.startswith('SNAP:'):
            return json.loads(line[5:]), None
    return None, (p.stderr or p.stdout or '')[-1500:]


def main():
    args = sys.argv[1:]
    if args and args[0] == '--worker':
        return worker()
    if len(args) != 4 or args[0] != '--real' or args[2] != '--fixed':
        print('usage: _qty_dual_mode_verify.py --real <REAL.db> --fixed <FIXED.db>')
        return 2

    real, fixed = args[1], args[3]
    print('REAL :', real)
    print('FIXED:', fixed)
    a, ea = run_worker(real)
    b, eb = run_worker(fixed)
    if a is None or b is None:
        print('WORKER FAILED real:', ea, ' fixed:', eb)
        return 1

    print('real  db:', a['db'])
    print('fixed db:', b['db'])
    # db 元数据本来就该不同，单独校验后从对比里剔除
    expect = {
        'real': {'user_version': 0, 'row_factory': 'QtyRow', 'ledger_quantity_typeof': 'real'},
        'fixed': {'user_version': 2, 'row_factory': 'QtyRow', 'ledger_quantity_typeof': 'integer'},
    }
    meta_ok = (a['db'] == expect['real'] and b['db'] == expect['fixed'])
    print('schema meta match:', meta_ok)
    a.pop('db'); b.pop('db')

    diffs = _diff(a, b)
    print('snapshot keys:', len(a))
    print('differences:', len(diffs))
    for d in diffs[:40]:
        print('  DIFF', d)
    ok = meta_ok and not diffs
    print('VERDICT:', 'PASS - REAL 与 x10000 定点库对上层逐值一致' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
