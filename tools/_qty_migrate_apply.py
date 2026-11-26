# -*- coding: utf-8 -*-
"""库存账本 ×10000 定点整数迁移 —— 正式落库脚本（四步 SOP 打包）。

⚠️ 默认 **dry-run**：全流程都在临时副本上跑，**绝不打开生产库写**。
   只有显式 ``--apply`` 才动生产库，且必须同时给 ``--service-stopped``。

用法:
    # 1) 演练（可在服务运行时做，全程只读生产库）
    python -X utf8 tools/_qty_migrate_apply.py --dry-run

    # 2) 落库（必须先停 5050，含 debug reloader）
    python -X utf8 tools/_qty_migrate_apply.py --apply --service-stopped

四步 SOP（与 CLAUDE.md 的商品档案批量维护 SOP 同规格）:
    1. WAL 一致性备份 sqlite3.backup() → D:\\BAK\\worklog_YYYYMMDD_HHmm.db
       并逐表校验 48 张表行数 + integrity_check
    2. 从备份复制副本 → 跑 _qty_migrate_full_drill.py（真 DDL 迁移）
       → _qty_dual_mode_verify.py（REAL/定点双库逐值对比）
       → _qty_write_probe.py（写入闭环 + 三个只追加触发器）
       三个全 PASS 才允许继续，缺一不可
    3. 显式 4 表 8 列清单 + 事务内断言：
       PRAGMA foreign_keys=OFF + BEGIN IMMEDIATE
       CREATE <t>_new(数量列 INTEGER) → INSERT SELECT CAST(ROUND(col*10000) AS INTEGER)
       → DROP → RENAME → 重建索引/触发器
       → 事务内逐值 round-trip 校验 + balance_after 整数重算
       → audit_log 记一次「流水表重建」例外 → PRAGMA user_version=2 → COMMIT
       任何断言失败即 ROLLBACK（版本号不会单独留成 2）
    4. 独立进程复核：从落库后的库复制一份，WORKLOG_DB 指向副本，
       用真实 app 渲染 /stock-count/11，检查 typeof / user_version / 页面数值

回滚（迁移后发现任何问题）:
    停服 → 把第 1 步生成的备份覆盖回 worklog.db → 启动服务。
    备份是 REAL + user_version=0，代码侧 REAL 模式行为与迁移前完全一致。

⚠️ 关于 models/_init.py 的 DDL：
    落库后**不要**把 8 列 DDL 改成 INTEGER。CREATE TABLE IF NOT EXISTS 只影响全新库，
    全新库若建成 INTEGER 而 user_version=0，会被 models/qty.py 的 fail-closed 断言
    直接拒绝启动；保持 REAL 时，存量定点库不受 init_db() 影响（已实测 UNCHANGED=True），
    全新库 REAL + version=0 也自洽。_rebuild_table_for_fk 幂等（FK 齐全即跳过），
    万一将来触发重建，fail-closed 也会拦住而不是错账。
"""
import argparse
import datetime
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROD_DB = ROOT / 'worklog.db'
TOOLS = ROOT / 'tools'
PY = sys.executable

SCALE = 10000
S = Decimal(SCALE)
TABLE_ORDER = ('stock_postings', 'stock_ledger', 'product_stock', 'stock_count_items')
COLS = {
    'stock_postings': ('posted_qty',),
    'stock_ledger': ('quantity', 'raw_quantity', 'factor', 'balance_after'),
    'product_stock': ('quantity',),
    'stock_count_items': ('book_quantity', 'actual_quantity'),
}
EXPECTED_COL_COUNT = sum(len(v) for v in COLS.values())   # 必须是 8


def log(msg):
    print('[apply] ' + msg, flush=True)


def run_tool(script, args, env=None, timeout=600):
    cmd = [PY, '-X', 'utf8', str(TOOLS / script)] + [str(a) for a in args]
    p = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True,
                       text=True, encoding='utf-8', errors='replace', timeout=timeout)
    return p.returncode, (p.stdout or ''), (p.stderr or '')


def port_5050_open():
    s = socket.socket()
    s.settimeout(1.0)
    try:
        s.connect(('127.0.0.1', 5050))
        return True
    except OSError:
        return False
    finally:
        s.close()


def snapshot(conn, table):
    names = [r['name'] for r in conn.execute('PRAGMA table_info("%s")' % table)]
    rows = conn.execute('SELECT %s FROM "%s" ORDER BY id' %
                        (','.join('"%s"' % n for n in names), table)).fetchall()
    return names, [dict(zip(names, r)) for r in rows]


def assert_real_schema(conn):
    """落库前置：user_version=0 且 8 列全 REAL，防重复执行 / 防打错库。"""
    ver = conn.execute('PRAGMA user_version').fetchone()[0]
    assert ver == 0, 'user_version=%s，库已迁移或不是目标库，拒绝执行' % ver
    found = 0
    for t in TABLE_ORDER:
        info = {r['name']: r['type'] for r in conn.execute('PRAGMA table_info("%s")' % t)}
        for c in COLS[t]:
            assert info.get(c) == 'REAL', '%s.%s 期望 REAL，实际 %r' % (t, c, info.get(c))
            found += 1
    assert found == EXPECTED_COL_COUNT == 8, '列数异常: %d' % found
    assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
    return {t: conn.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
            for t in TABLE_ORDER}


def wal_backup(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    s = sqlite3.connect('file:%s?mode=ro' % Path(src).as_posix(), uri=True)
    d = sqlite3.connect(str(dst))
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()
    return dst


def verify_backup(src, bak):
    a = sqlite3.connect('file:%s?mode=ro' % Path(src).as_posix(), uri=True)
    b = sqlite3.connect('file:%s?mode=ro' % Path(bak).as_posix(), uri=True)
    tabs = [r[0] for r in a.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    diffs = []
    for t in tabs:
        na = a.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
        nb = b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
        if na != nb:
            diffs.append((t, na, nb))
    ia = a.execute('PRAGMA integrity_check').fetchone()[0]
    ib = b.execute('PRAGMA integrity_check').fetchone()[0]
    a.close()
    b.close()
    assert not diffs, '备份表行数不一致: %r' % diffs
    assert ia == ib == 'ok', 'integrity: src=%s bak=%s' % (ia, ib)
    return len(tabs)


def migrate_transaction(target, backup_path, row_counts):
    """SOP 3：显式清单 + 断言事务。任何失败都 ROLLBACK，版本号原子。"""
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    before = {t: snapshot(conn, t) for t in TABLE_ORDER}
    objs = [dict(o) for o in conn.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master "
        "WHERE type IN ('index','trigger') AND sql IS NOT NULL "
        "AND tbl_name IN ('stock_postings','stock_ledger','product_stock','stock_count_items')")]
    fk_before = {t: [tuple(r) for r in conn.execute('PRAGMA foreign_key_list("%s")' % t)]
                 for t in TABLE_ORDER}
    ddls = {t: conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()[0]
        for t in TABLE_ORDER}

    checks = {'tables': len(TABLE_ORDER), 'columns': 0, 'values': 0,
              'balance_rows': 0, 'indexes': 0, 'triggers': 0}
    conn.execute('PRAGMA foreign_keys=OFF')
    conn.execute('BEGIN IMMEDIATE')
    try:
        for t in TABLE_ORDER:
            ddl = ddls[t]
            new_ddl = re.sub(r'(CREATE TABLE\s+"?)%s("?)' % re.escape(t),
                             lambda m: m.group(1) + t + '_new' + m.group(2), ddl, count=1)
            assert new_ddl != ddl, '%s: 表名替换失败' % t
            for col in COLS[t]:
                new_ddl, n = re.subn(r'(\b%s\s+)REAL' % re.escape(col),
                                     r'\1INTEGER', new_ddl)
                assert n == 1, '%s.%s REAL 替换失败 (n=%d)' % (t, col, n)
                checks['columns'] += 1
            conn.execute(new_ddl)
            names = before[t][0]
            expr = ', '.join(
                'CAST(ROUND("%s"*%d) AS INTEGER)' % (c, SCALE) if c in COLS[t] else '"%s"' % c
                for c in names)
            conn.execute('INSERT INTO "%s_new" (%s) SELECT %s FROM "%s"' % (
                t, ','.join('"%s"' % c for c in names), expr, t))
            got = conn.execute('SELECT COUNT(*) FROM "%s_new"' % t).fetchone()[0]
            assert got == row_counts[t], '%s 行数 %d != 期望 %d' % (t, got, row_counts[t])
            conn.execute('DROP TABLE "%s"' % t)
            conn.execute('ALTER TABLE "%s_new" RENAME TO "%s"' % (t, t))

        for o in objs:
            if o['type'] == 'index':
                conn.execute(o['sql'])
                checks['indexes'] += 1
        for o in objs:
            if o['type'] == 'trigger':
                conn.execute(o['sql'])
                checks['triggers'] += 1

        # ── 事务内逐值校验：失败即回滚 ──────────────────────────
        for t in TABLE_ORDER:
            names, old_rows = before[t]
            new_rows = conn.execute('SELECT %s FROM "%s" ORDER BY id' %
                                    (','.join('"%s"' % n for n in names), t)).fetchall()
            assert len(new_rows) == len(old_rows), '%s 迁移后行数变化' % t
            for col in COLS[t]:
                for old, new in zip(old_rows, new_rows):
                    ov, nv = old[col], new[col]
                    if ov is None:
                        assert nv is None, '%s.%s NULL 变值' % (t, col)
                    else:
                        exp = int(Decimal(str(ov)) * S)
                        assert nv == exp and type(nv) is int, \
                            '%s.%s 值 %r -> %r 期望 %r' % (t, col, ov, nv, exp)
                    checks['values'] += 1

        led = conn.execute('SELECT id,warehouse_id,product_id,quantity,balance_after '
                           'FROM stock_ledger ORDER BY id').fetchall()
        run = {}
        for r in led:
            key = (r['warehouse_id'], r['product_id'])
            run[key] = run.get(key, 0) + r['quantity']
            assert run[key] == r['balance_after'], \
                'ledger id=%s balance_after 整数重算不符' % r['id']
            checks['balance_rows'] += 1

        for t in TABLE_ORDER:
            assert [tuple(r) for r in conn.execute('PRAGMA foreign_key_list("%s")' % t)] \
                   == fk_before[t], '%s 外键清单变化' % t
        assert conn.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'

        # A 档「流水只追加」的唯一一次例外，必须留审计痕迹
        detail = json.dumps({
            'reason': '库存数量列 REAL -> x10000 定点 INTEGER',
            'scale': SCALE,
            'tables': {t: list(COLS[t]) for t in TABLE_ORDER},
            'rows': row_counts,
            'backup': str(backup_path),
            'note': 'stock_ledger 为重建表，是流水只追加原则的唯一例外;'
                    '逐值 round-trip 与 balance_after 整数重算均在事务内校验通过',
        }, ensure_ascii=False)
        conn.execute(
            'INSERT INTO audit_log (action, entity_type, entity_id, user_id, detail, created_at) '
            "VALUES (?,?,?,?,?,datetime('now','localtime'))",
            ('stock_qty_fixedpoint_migration', 'database', 0, 0, detail))
        conn.execute('PRAGMA user_version = 2')
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.close()
    return checks


def independent_verify(target, workdir):
    """SOP 4：独立进程 + 只读副本，确认 typeof/version/页面数值。"""
    cp = workdir / 'worklog_qty_apply_verify.db'
    # 必须走 backup()：落库后主库可能还有未 checkpoint 的 WAL 页，
    # 直接 copyfile 会漏数据（备份同理）。
    wal_backup(target, cp)
    code = r'''
import json, re, sqlite3
from app import app
from models._db import get_db
out = {}
c = get_db()
out['user_version'] = c.execute('PRAGMA user_version').fetchone()[0]
out['typeof'] = dict(c.execute(
    'SELECT typeof(quantity), quantity FROM stock_ledger ORDER BY id DESC LIMIT 1').fetchone())
out['count11_raw'] = [list(r) for r in c.execute(
    'SELECT product_id, actual_quantity, typeof(actual_quantity) '
    'FROM stock_count_items WHERE count_id=11 ORDER BY product_id')]
out['count11_via_row'] = [r['actual_quantity'] for r in c.execute(
    'SELECT actual_quantity FROM stock_count_items WHERE count_id=11 ORDER BY product_id')]
out['product_stock_504'] = c.execute(
    'SELECT quantity FROM product_stock WHERE product_id=504').fetchone()['quantity']
sid = c.execute('SELECT id FROM staff WHERE is_active=1 ORDER BY id LIMIT 1').fetchone()[0]
c.close()
with app.test_client() as cl:
    cl.post('/login', data={'staff_id': sid})
    r = cl.get('/stock-count/11')
    h = r.get_data(as_text=True)
    out['http_status'] = r.status_code
    out['num_cells'] = [re.sub(r'<[^>]+>', '', m).strip()
                        for m in re.findall(r'<td class="num"[^>]*>(.*?)</td>', h, re.S)]
print('VERIFY:' + json.dumps(out, ensure_ascii=False, default=str))
'''
    env = os.environ.copy()
    env['WORKLOG_DB'] = str(cp)
    p = subprocess.run([PY, '-X', 'utf8', '-c', code], cwd=str(ROOT), env=env,
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', timeout=180)
    line = next((l for l in (p.stdout or '').splitlines() if l.startswith('VERIFY:')), None)
    if line is None:
        raise RuntimeError('独立进程无输出: %s' % (p.stderr or '')[-1500:])
    data = json.loads(line[len('VERIFY:'):])
    assert data['user_version'] == 2
    assert data['typeof']['typeof(quantity)'] == 'integer'
    assert all(t == 'integer' for _, _, t in data['count11_raw'])
    assert data['count11_via_row'] == [27720.0, 5808.0], data['count11_via_row']
    assert data['product_stock_504'] == 27720.0, data['product_stock_504']
    assert data['http_status'] == 200
    joined = ' '.join(data['num_cells'])
    assert '277200000' not in joined and '58080000' not in joined, joined
    assert '27720' in joined and '5808' in joined, joined
    return data


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true', help='真正写生产库（默认 dry-run）')
    ap.add_argument('--dry-run', action='store_true', help='显式演练模式，与 --apply 互斥')
    ap.add_argument('--service-stopped', action='store_true', help='显式确认 5050 已停')
    ap.add_argument('--db', default=str(PROD_DB))
    args = ap.parse_args()
    assert not (args.apply and args.dry_run), '--apply 与 --dry-run 互斥'

    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    workdir = Path(tempfile.gettempdir()) / ('qty_apply_' + ts)
    workdir.mkdir(parents=True, exist_ok=True)
    apply = args.apply
    report = {'mode': 'APPLY' if apply else 'DRY-RUN', 'workdir': str(workdir)}

    if apply:
        assert Path(args.db).resolve() == PROD_DB.resolve(), \
            '--apply 只能对生产库 %s 执行' % PROD_DB
        assert args.service_stopped, '--apply 必须显式给 --service-stopped'
        assert not port_5050_open(), '5050 仍在监听，先停服（含 debug reloader）'
        target = PROD_DB
        backup_dir = Path('D:/BAK')
    else:
        # dry-run：从现有备份复制一份模拟生产库，全流程照跑但不碰真库
        seed = Path('D:/BAK/worklog_20261125_1944.db')
        assert seed.exists(), '缺少演练种子备份 %s' % seed
        target = workdir / 'worklog_dry.db'
        shutil.copyfile(seed, target)
        backup_dir = workdir
        log('dry-run 目标 = %s（生产库只读，不写）' % target)
    report['target'] = str(target)

    # ── 前置断言 ────────────────────────────────────────────────
    pre = sqlite3.connect('file:%s?mode=ro' % Path(target).as_posix(), uri=True)
    pre.row_factory = sqlite3.Row
    row_counts = assert_real_schema(pre)
    report['pre_rows'] = row_counts
    pre.close()
    log('前置断言 PASS: user_version=0 / 8 列 REAL / integrity ok / 行数 %s' % row_counts)

    # ── SOP 1 备份 ──────────────────────────────────────────────
    bak = backup_dir / ('worklog_%s.db' % ts)
    wal_backup(target, bak)
    report['backup'] = str(bak)
    report['backup_tables'] = verify_backup(target, bak)
    log('SOP1 备份 PASS: %s (%d 表行数一致)' % (bak, report['backup_tables']))

    # ── SOP 2 副本演练（三个脚本全 PASS 才继续） ─────────────────
    real_cp = workdir / 'worklog_real.db'
    shutil.copyfile(bak, real_cp)
    drill_db = workdir / 'worklog_drill.db'
    shutil.copyfile(bak, drill_db)

    rc, out, err = run_tool('_qty_migrate_full_drill.py', [drill_db])
    assert rc == 0, '演练脚本失败 rc=%s err=%s' % (rc, err[-1200:])
    drill = json.loads(out[out.find('{'):])
    assert drill['verdict'].startswith('PASS'), drill['verdict']
    assert drill['user_version'] == 2
    assert not drill['migration_failures']
    assert drill['balance_recompute']['mismatch'] == 0
    report['drill'] = {'verdict': drill['verdict'],
                       'columns': len(drill['columns']),
                       'balance': drill['balance_recompute'],
                       'triggers': drill['triggers'],
                       'fk_unchanged': drill['fk_unchanged']}
    log('SOP2 迁移演练 PASS: %d 列 / balance %s / 触发器 %s'
        % (len(drill['columns']), drill['balance_recompute'], len(drill['triggers'])))

    rc, out, err = run_tool('_qty_dual_mode_verify.py',
                            ['--real', real_cp, '--fixed', drill_db])
    assert rc == 0, '双库对比失败 rc=%s\n%s\n%s' % (rc, out[-1500:], err[-800:])
    report['dual_mode'] = out.strip().splitlines()[-1] if out.strip() else 'rc=0'
    log('SOP2 双库逐值对比 PASS: %s' % report['dual_mode'])

    rc, out, err = run_tool('_qty_write_probe.py', [drill_db])
    assert rc == 0 and 'PASS' in out, \
        '写入探针失败 rc=%s\n%s\n%s' % (rc, out[-1500:], err[-800:])
    report['write_probe'] = next(
        (l.strip() for l in out.splitlines() if 'verdict' in l or '17/17' in l),
        'PASS (rc=0)')
    log('SOP2 写入探针 PASS: %s' % report['write_probe'])

    # ── SOP 3 显式清单 + 断言事务 ────────────────────────────────
    checks = migrate_transaction(target, bak, row_counts)
    report['transaction'] = checks
    log('SOP3 事务 COMMIT: %s' % checks)

    # ── SOP 4 独立进程复核 ───────────────────────────────────────
    ver = independent_verify(target, workdir)
    report['independent_verify'] = ver
    log('SOP4 独立进程复核 PASS: version=%s typeof=%s count11=%s'
        % (ver['user_version'], ver['typeof'], ver['count11_via_row']))

    report['verdict'] = 'PASS'
    report['rollback'] = ('停服 → copy "%s" 覆盖 "%s" → 启动服务'
                          % (bak, target))
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str), flush=True)
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as e:
        print('[apply] FAILED: %s: %s' % (type(e).__name__, e), file=sys.stderr, flush=True)
        raise SystemExit(1)
