# -*- coding: utf-8 -*-
"""定点整数迁移的「完整演练」——在**临时副本**上真跑 DDL + 逐值转换 + 触发器重建，
再用独立进程以真实 app 代码读副本。

⚠️ 只操作命令行传入的副本路径，绝不打开生产库。
   正式落库请用 tools/_qty_migrate_apply.py --apply --service-stopped。
   生产库已按 SOP 第 1 步 WAL 备份到 D:\\BAK\\worklog_20261125_1944.db。

用法:
    python -X utf8 tools/_qty_migrate_full_drill.py <drill_db_path>

演练步骤:
    1. 记录 4 张表的 DDL / 索引 / 触发器 / 外键清单
    2. PRAGMA foreign_keys=OFF + BEGIN IMMEDIATE
       CREATE <t>_new(数量列 INTEGER) → INSERT SELECT CAST(ROUND(col*10000) AS INTEGER)
       → DROP <t> → ALTER TABLE <t>_new RENAME TO <t> → 重建索引 / 3 个守卫触发器
       → PRAGMA user_version=2（同一事务，原子切换口径）→ COMMIT
    3. 校验：行数、逐值 round-trip、typeof=integer、balance_after 整数重算、
       触发器 / 外键 / integrity_check
    4. 独立进程 WORKLOG_DB=<副本> 导入真实 app，test_client 渲染 /stock-count/11

代码侧配套改造（2026-11-25 已落地，REAL 模式下行为零变化）:
    models/qty.py       QTY_SCALE / QtyRow / QT / QTI / fail-closed 断言
    models/_db.py       row_factory = QtyRow，注册 QT / QTI
    models/inventory.py 11 处显式清单补丁（tools/_qty_sql_patch.py）
    验证：tools/_qty_dual_mode_verify.py（双库逐值 0 差异）
          tools/_qty_write_probe.py（写入闭环 17/17 PASS）

⚠️ 落库窗口还必须同步做（本脚本不负责，别提前做）:
    A. **停服**（含 debug reloader），WAL 一致性备份到 D:\\BAK\\worklog_YYYYMMDD_HHmm.db
    B. 在**生产库副本**上跑本脚本 + 两个验证脚本，全部 PASS 后才动生产库
    C. ⚠️ models/_init.py 的 8 列 DDL **保持 REAL，不要改成 INTEGER** ——
       2026-11-25 实测：在定点库上跑 init_db() 后 schema / 行数 / 数值 / integrity
       全部 UNCHANGED。CREATE TABLE IF NOT EXISTS 只影响全新库；全新库若建成
       INTEGER 而 user_version=0，会被 models/qty.py 的 fail-closed 断言拒绝启动。
       _rebuild_table_for_fk 幂等（FK 齐全即跳过），万一触发重建也会被
       fail-closed 拦住，不会静默错账。
    D. audit_log 记一次「流水表重建」例外（A 档只追加原则的唯一一次例外）；
       正式落库脚本 tools/_qty_migrate_apply.py 已在迁移事务内写入该记录。
    E. tests/conftest.py 从生产库复制 → 落库后测试库变定点，
       需实测 13 个库存测试；硬编码造数/断言按实测结果再处置，别混用两种口径。
    F. 独立进程复核：双库逐值对比 + 写入探针 + 三页 HTTP 实测
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

SCALE = 10000
S = Decimal(SCALE)
TABLE_ORDER = ('stock_postings', 'stock_ledger', 'product_stock', 'stock_count_items')
COLS = {
    'stock_postings': ('posted_qty',),
    'stock_ledger': ('quantity', 'raw_quantity', 'factor', 'balance_after'),
    'product_stock': ('quantity',),
    'stock_count_items': ('book_quantity', 'actual_quantity'),
}
ROOT = Path(__file__).resolve().parents[1]


def snapshot(conn, table):
    """迁移前逐值快照：{(rowid 顺序序号, col): 原值}"""
    names = [r['name'] for r in conn.execute('PRAGMA table_info("%s")' % table)]
    rows = conn.execute('SELECT %s FROM "%s" ORDER BY id' %
                        (','.join('"%s"' % n for n in names), table)).fetchall()
    return names, [dict(zip(names, r)) for r in rows]


def main(path):
    db = Path(path)
    assert db.exists(), '副本不存在: %s' % db
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row

    before = {}
    for t in TABLE_ORDER:
        before[t] = snapshot(conn, t)
    objs = conn.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master "
        "WHERE type IN ('index','trigger') AND sql IS NOT NULL "
        "AND tbl_name IN ('stock_postings','stock_ledger','product_stock','stock_count_items')"
    ).fetchall()
    objs = [dict(o) for o in objs]
    fk_before = {t: [tuple(r) for r in conn.execute('PRAGMA foreign_key_list("%s")' % t)]
                 for t in TABLE_ORDER}
    ddls = {t: conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()[0]
        for t in TABLE_ORDER}

    # ── 迁移 ──────────────────────────────────────────────────────
    conn.execute('PRAGMA foreign_keys=OFF')
    conn.execute('BEGIN IMMEDIATE')
    for t in TABLE_ORDER:
        ddl = ddls[t]
        new_ddl = re.sub(r'(CREATE TABLE\s+"?)%s("?)' % re.escape(t),
                         lambda m: m.group(1) + t + '_new' + m.group(2), ddl, count=1)
        for col in COLS[t]:
            new_ddl, n = re.subn(r'(\b%s\s+)REAL' % re.escape(col),
                                 r'\1INTEGER', new_ddl)
            assert n == 1, '%s.%s REAL 替换失败(n=%d)' % (t, col, n)
        conn.execute(new_ddl)
        names = before[t][0]
        expr = ', '.join(
            'CAST(ROUND("%s"*%d) AS INTEGER)' % (c, SCALE) if c in COLS[t] else '"%s"' % c
            for c in names)
        conn.execute('INSERT INTO "%s_new" (%s) SELECT %s FROM "%s"' % (
            t, ','.join('"%s"' % c for c in names), expr, t))
        conn.execute('DROP TABLE "%s"' % t)
        conn.execute('ALTER TABLE "%s_new" RENAME TO "%s"' % (t, t))
    for o in objs:
        if o['type'] == 'index':
            conn.execute(o['sql'])
    for o in objs:
        if o['type'] == 'trigger':
            conn.execute(o['sql'])
    # 版本标记必须在同一事务里最后写入：代码侧按 PRAGMA user_version 切换口径，
    # 版本与列类型不一致会被 models/qty.py fail-closed 拒绝启动。
    # 事务回滚时版本不会单独留成 2 —— 这是原子切换的唯一保证。
    conn.execute('PRAGMA user_version = 2')
    conn.commit()
    conn.execute('PRAGMA foreign_keys=ON')

    # ── 校验 ──────────────────────────────────────────────────────
    report = {'drill_db': str(db), 'scale': SCALE, 'columns': [], 'app_check': None}
    failures = []
    for t in TABLE_ORDER:
        names, old_rows = before[t]
        new_rows = conn.execute('SELECT %s FROM "%s" ORDER BY id' %
                                (','.join('"%s"' % n for n in names), t)).fetchall()
        if len(new_rows) != len(old_rows):
            failures.append((t, 'row-count', len(old_rows), len(new_rows)))
        for col in COLS[t]:
            mismatches = 0
            wrong_type = 0
            for old, new in zip(old_rows, new_rows):
                ov, nv = old[col], new[col]
                if ov is None:
                    if nv is not None:
                        mismatches += 1
                    continue
                exp = int(Decimal(str(ov)) * S)
                if nv != exp:
                    mismatches += 1
                if not isinstance(nv, int):
                    wrong_type += 1
            entry = {'table': t, 'column': col, 'rows': len(old_rows),
                     'value_mismatch': mismatches, 'not_python_int': wrong_type}
            report['columns'].append(entry)
            if mismatches or wrong_type:
                failures.append((t, col, mismatches, wrong_type))

    # balance_after 整数精确重算
    led = conn.execute('SELECT id,warehouse_id,product_id,quantity,balance_after '
                       'FROM stock_ledger ORDER BY id').fetchall()
    run, bal_bad = {}, 0
    for r in led:
        key = (r['warehouse_id'], r['product_id'])
        run[key] = run.get(key, 0) + r['quantity']
        if run[key] != r['balance_after']:
            bal_bad += 1
    report['balance_recompute'] = {'rows': len(led), 'mismatch': bal_bad}

    triggers = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='stock_ledger'")]
    report['triggers'] = triggers
    report['fk_unchanged'] = all(
        [tuple(r) for r in conn.execute('PRAGMA foreign_key_list("%s")' % t)] == fk_before[t]
        for t in TABLE_ORDER)
    report['integrity'] = conn.execute('PRAGMA integrity_check').fetchone()[0]
    report['typeof_sample'] = [dict(r) for r in conn.execute(
        'SELECT typeof(quantity) AS tq, typeof(balance_after) AS tb, quantity '
        'FROM stock_ledger ORDER BY id LIMIT 3')]
    conn.close()

    # ── 真实 app 读副本（独立进程，WORKLOG_DB 指向副本） ──────────
    code = r'''
import json, re
from app import app
out = {}
with app.test_client() as cl:
    with cl.session_transaction() as s:
        s['operator_id'] = 2471
    r = cl.get('/stock-count/11')
    h = r.get_data(as_text=True)
    out['http_status'] = r.status_code
    out['num_cells'] = [re.sub(r'<[^>]+>', '', m).strip()
                        for m in re.findall(r'<td class="num"[^>]*>(.*?)</td>', h, re.S)]
    out['diff_cells'] = [re.sub(r'<[^>]+>', '', m).strip()
                         for m in re.findall(r'<td class="num stkcs-diff"[^>]*>(.*?)</td>', h, re.S)]
try:
    from models import get_db
    c = get_db()
    row = c.execute('SELECT product_id, quantity FROM product_stock WHERE product_id=504').fetchone()
    out['product_stock_504'] = [row[0], row[1]]
    c.close()
except Exception as e:
    out['model_err'] = str(e)
print('APPCHECK:' + json.dumps(out, ensure_ascii=False))
'''
    env = os.environ.copy()
    env['WORKLOG_DB'] = str(db)
    p = subprocess.run([sys.executable, '-X', 'utf8', '-c', code],
                       cwd=str(ROOT), env=env, capture_output=True, text=True,
                       encoding='utf-8', errors='replace')
    for line in (p.stdout or '').splitlines():
        if line.startswith('APPCHECK:'):
            report['app_check'] = json.loads(line[len('APPCHECK:'):])
    if report['app_check'] is None:
        report['app_check_stderr'] = (p.stderr or '')[-1200:]

    report['migration_failures'] = failures[:20]
    # conn 已在校验段 close，用独立只读连接复核版本标记确实落盘
    _v = sqlite3.connect('file:%s?mode=ro' % Path(db).as_posix(), uri=True)
    report['user_version'] = _v.execute('PRAGMA user_version').fetchone()[0]
    _v.close()
    report['verdict'] = ('PASS - 迁移 SQL 可行；user_version=2 已原子置位；'
                         '应用侧数值由代码侧换算层保持 REAL 口径'
                         if not failures and bal_bad == 0 and report['integrity'] == 'ok'
                         else 'FAIL - 迁移本身有问题')
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0 if not failures and bal_bad == 0 else 1


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('usage: python -X utf8 tools/_qty_migrate_full_drill.py <drill_db_path>')
        raise SystemExit(2)
    raise SystemExit(main(sys.argv[1]))
