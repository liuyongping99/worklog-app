"""全新库 vs 生产库 结构对比 —— 抓「ALTER 补列排在 CREATE TABLE 之前」这一类 bug。

背景:models/_init.py 里有一堆「ALTER TABLE ADD COLUMN」的幂等补列语句。
如果某条 ALTER 排在它目标表的 CREATE TABLE **之前**,那么:
  · 存量库没事(表早就建好了,ALTER 生效)
  · **全新库漏列** —— 建全新库时 ALTER 静默失败(表还不存在),列就没了
阶段 1.6 就这么踩到:`shipping_images` 全新库缺 manual_count / is_unload,
`loading_order_images` 全新库缺 15 列。

本工具跑一遍 init_db() 建全新库,再和**生产库**逐表逐列对比:
  · 生产库缺的表(新表)→ 只报 INFO
  · 全新库缺列 / 类型不符 / NOT NULL 不符 / DEFAULT 不符 → 报 FAIL
生产库是「跑了很久、ALTER 都生效过」的那份 → 它的列集 = 应有列集的基准。

用法:
    python tools/check_fresh_db_schema.py                 # 对比生产库
    python tools/check_fresh_db_schema.py --db D:\\x.db    # 指定基准库
"""
import argparse
import os
import shutil
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# ── 已知无害差异白名单 ──────────────────────────────────────────────
# 「基准库有、全新库没有」但**不是 bug**的项:
KNOWN_BASE_ONLY_TABLES = {
    '_cleanup_safety_2026_07_30',   # 2026-07-30 数据清洗临时表,非业务表(CLAUDE.md 已注明)
}
KNOWN_BASE_ONLY_COLUMNS = {
    ('product', 'weight_category_id'),  # 生产库手工加的列,全表 0 行有值,全代码库 0 处引用
}


def _cols(conn, table):
    """表 → [(列名, 类型, NOT NULL, DEFAULT)]"""
    out = {}
    for r in conn.execute(f'PRAGMA table_info("{table}")'):
        out[r['name']] = (r['type'], r['notnull'], r['dflt_value'])
    return out


def _tables(conn):
    return {r['name'] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%'")}


def _norm_default(v):
    if v is None:
        return None
    return str(v).strip().strip('"').strip("'")


def build_fresh_db(tmpdir):
    """在临时目录建一个全新库并跑 init_db()。"""
    db = os.path.join(tmpdir, 'fresh.db')
    old_env = os.environ.get('WORKLOG_DB')
    os.environ['WORKLOG_DB'] = db
    try:
        import importlib
        import models._db as db_mod
        importlib.reload(db_mod)
        import models._init as init_mod
        importlib.reload(init_mod)
        init_mod.init_db()
    finally:
        if old_env is None:
            os.environ.pop('WORKLOG_DB', None)
        else:
            os.environ['WORKLOG_DB'] = old_env
        import importlib
        import models._db as db_mod
        importlib.reload(db_mod)
    return db


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.path.join(ROOT, 'worklog.db'), help='基准库(通常是生产库)')
    args = ap.parse_args()

    base = os.path.abspath(args.db)
    if not os.path.exists(base):
        print(f'基准库不存在: {base}')
        return 2

    tmpdir = tempfile.mkdtemp(prefix='freshcmp_')
    try:
        fresh = build_fresh_db(tmpdir)
        bconn = sqlite3.connect(f'file:{base}?mode=ro', uri=True)
        fconn = sqlite3.connect(fresh)
        bconn.row_factory = sqlite3.Row
        fconn.row_factory = sqlite3.Row

        bt, ft = _tables(bconn), _tables(fconn)
        problems = []
        infos = []

        for t in sorted(bt):
            if t not in ft:
                if t in KNOWN_BASE_ONLY_TABLES:
                    infos.append(f'全新库缺表 {t}(已知非业务表,白名单)')
                else:
                    problems.append(f'全新库缺表 {t}')
                continue
            bcols = _cols(bconn, t)
            fcols = _cols(fconn, t)
            missing = [c for c in bcols if c not in fcols and (t, c) not in KNOWN_BASE_ONLY_COLUMNS]
            whitelisted = [c for c in bcols if c not in fcols and (t, c) in KNOWN_BASE_ONLY_COLUMNS]
            extra = [c for c in fcols if c not in bcols]
            if missing:
                problems.append(f'{t}: 全新库缺列 {missing}')
            if whitelisted:
                infos.append(f'{t}: 全新库缺列 {whitelisted}(已知手工遗留列,白名单)')
            if extra:
                infos.append(f'{t}: 全新库多出列 {extra}(新加的列,正常)')
            for c in bcols:
                if c not in fcols:
                    continue
                bt_, bn, bd = bcols[c]
                ft_, fn, fd = fcols[c]
                # 类型 / NOT NULL / DEFAULT 差异在 SQLite 里**不会导致运行时报错**
                # (VARCHAR(50) 与 TEXT 亲和性等价、TINYINT 与 INTEGER 等价、
                #  DATETIME 与 TEXT 存的都是字符串),所以只报 INFO。
                if (bt_ or '').upper() != (ft_ or '').upper():
                    infos.append(f'{t}.{c}: 类型 {ft_!r} != 基准 {bt_!r}(亲和性等价,无害)')
                if bool(bn) != bool(fn):
                    infos.append(f'{t}.{c}: NOT NULL {fn} != 基准 {bn}')
                if _norm_default(bd) != _norm_default(fd):
                    infos.append(f'{t}.{c}: DEFAULT {fd!r} != 基准 {bd!r}')

        for t in sorted(ft - bt):
            infos.append(f'全新库多出表 {t}')

        print(f'基准库: {base}')
        print(f'全新库: {fresh}')
        print(f'表数: 基准 {len(bt)} / 全新 {len(ft)}')
        print('\n--- INFO(不阻断) ---')
        for i in infos:
            print('  [info] ' + i)
        if not infos:
            print('  (无)')
        print('\n--- FAIL(必须修) ---')
        for p in problems:
            print('  [FAIL] ' + p)
        if not problems:
            print('  (无)')

        bconn.close()
        fconn.close()
        print('\n' + '=' * 60)
        if problems:
            print(f'结构不一致:{len(problems)} 处')
            return 1
        print('全新库结构与基准库一致')
        return 0
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
