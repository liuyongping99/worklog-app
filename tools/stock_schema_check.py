# -*- coding: utf-8 -*-
"""库存表结构体检(阶段 1 交付物)。

检查项:
  1. 7 张库存表存在,列 / 类型 / NOT NULL / DEFAULT 与预期一致
  2. 三张订单表都有 warehouse_id(INTEGER NOT NULL DEFAULT 1)
  3. 存量订单的 warehouse_id 全部 = 1(默认仓)
  4. warehouses 种子行存在(FR 芙蓉仓, is_default=1)
  5. 索引齐全
  6. 外键齐全(阶段 1.6 B 方案:5 张库存表的 8 条 FK 一条不漏)
  7. 只追加触发器齐全 + 触发器体只做守卫(A3 硬规则)
  8. --idempotent: 把库复制到临时文件,对副本连跑两次 init_db(),
     比对「表清单 + 每表行数」,确认重复执行不破坏结构也不改数据

⚠️ 另有一个**跨库**体检工具(抓「全新库缺列」这一类 bug):
    python tools/check_fresh_db_schema.py
    —— 拿全新库跟生产库逐表逐列比,专治「ALTER 补列排在 CREATE TABLE 之前」
       导致「生产库正常、全新库缺列」的问题。

用法:
    python tools/stock_schema_check.py                 # 体检当前库
    python tools/stock_schema_check.py --idempotent    # 额外跑幂等性验证
    python tools/stock_schema_check.py --db D:\\x.db    # 指定库
"""
import argparse
import os
import shutil
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 7 张库存表的预期列:(列名, 类型关键字, 是否 NOT NULL, DEFAULT 字面量 或 None 表示不校验)
EXPECTED_TABLES = {
    'warehouses': [
        ('id', 'INTEGER', True, None),
        ('code', 'TEXT', True, None),
        ('name', 'TEXT', True, None),
        ('is_default', 'INTEGER', True, '0'),
        ('sort_order', 'INTEGER', True, '0'),
        ('status', 'INTEGER', True, '1'),
        ('created_at', 'TEXT', False, None),
        ('updated_at', 'TEXT', False, None),
    ],
    'product_stock': [
        ('id', 'INTEGER', True, None),
        ('warehouse_id', 'INTEGER', True, None),
        ('product_id', 'INTEGER', True, None),
        ('quantity', 'REAL', True, '0'),
        ('is_tracking', 'INTEGER', True, '0'),
        ('tracking_started_at', 'TEXT', False, None),
        ('updated_at', 'TEXT', False, None),
    ],
    'stock_ledger': [
        ('id', 'INTEGER', True, None),
        ('warehouse_id', 'INTEGER', True, None),
        ('biz_type', 'TEXT', True, None),
        ('uniq_key', 'TEXT', True, None),
        ('order_pk', 'INTEGER', True, '0'),
        ('record_id', 'INTEGER', True, '0'),
        ('product_id', 'INTEGER', True, None),
        ('quantity', 'REAL', True, None),
        ('unit', 'TEXT', True, None),
        ('raw_quantity', 'REAL', True, '0'),
        ('raw_unit', 'TEXT', True, "''"),
        ('factor', 'REAL', True, '1'),
        ('is_reversal', 'INTEGER', True, '0'),
        ('posting_id', 'INTEGER', False, None),
        ('operator_id', 'INTEGER', False, None),
        ('memo', 'TEXT', True, "''"),
        ('occurred_at', 'TEXT', True, "''"),
        ('balance_after', 'REAL', False, None),
        ('unit_cost', 'REAL', False, None),
        ('amount', 'REAL', False, None),
        ('created_at', 'TEXT', False, None),
    ],
    'stock_postings': [
        ('id', 'INTEGER', True, None),
        ('biz_type', 'TEXT', True, "'inbound'"),
        ('order_pk', 'INTEGER', True, None),
        ('warehouse_id', 'INTEGER', True, None),
        ('posted_at', 'TEXT', True, None),
        ('operator_id', 'INTEGER', False, None),
        ('operator_name', 'TEXT', False, None),
        ('status', 'TEXT', True, "'posted'"),
        ('reversed_at', 'TEXT', False, None),
        ('posted_count', 'INTEGER', True, '0'),
        ('posted_qty', 'REAL', True, '0'),
        ('skipped_count', 'INTEGER', True, '0'),
        ('note', 'TEXT', True, "''"),
    ],
    'stock_posting_skips': [
        ('id', 'INTEGER', True, None),
        ('posting_id', 'INTEGER', True, None),
        ('order_pk', 'INTEGER', True, None),
        ('record_id', 'INTEGER', True, None),
        ('product_name', 'TEXT', False, None),
        ('specification', 'TEXT', False, None),
        ('raw_quantity', 'TEXT', False, None),
        ('raw_unit', 'TEXT', False, None),
        ('reason_code', 'TEXT', True, None),
        ('reason_text', 'TEXT', True, None),
        ('resolved', 'INTEGER', True, '0'),
        ('created_at', 'TEXT', False, None),
    ],
    'stock_counts': [
        ('id', 'INTEGER', True, None),
        ('warehouse_id', 'INTEGER', True, '1'),
        ('title', 'TEXT', True, None),
        ('remark', 'TEXT', True, "''"),
        ('status', 'TEXT', True, "'open'"),
        ('total_items', 'INTEGER', True, '0'),
        ('counted_items', 'INTEGER', True, '0'),
        ('diff_items', 'INTEGER', True, '0'),
        ('created_by', 'INTEGER', False, None),
        ('created_at', 'TEXT', True, None),
        ('as_of', 'TEXT', True, "''"),
        ('closed_at', 'TEXT', False, None),
    ],
    'stock_count_items': [
        ('id', 'INTEGER', True, None),
        ('count_id', 'INTEGER', True, None),
        ('product_id', 'INTEGER', True, None),
        ('book_quantity', 'REAL', True, '0'),
        ('actual_quantity', 'REAL', False, None),
        ('counted_at', 'TEXT', False, None),
    ],
}

ORDER_TABLES = ('inbound_orders', 'shipping_orders', 'loading_orders')

EXPECTED_INDEXES = (
    'idx_product_stock_wh', 'idx_product_stock_product',
    'idx_stock_ledger_product', 'idx_stock_ledger_posting', 'idx_stock_ledger_created',
    'idx_stock_ledger_occurred',
    'idx_stock_postings_order',
    'idx_stock_skips_posting', 'idx_stock_skips_unresolved',
    'idx_stock_count_items_count',
)

# ⭐A3:流水只追加由 DB 层强制 —— 这几个触发器必须存在
EXPECTED_TRIGGERS = (
    'trg_stock_ledger_no_update',   # BEFORE UPDATE  → RAISE(ABORT)
    'trg_stock_ledger_no_delete',   # BEFORE DELETE  → RAISE(ABORT)
    'trg_stock_ledger_no_reuse',    # BEFORE INSERT + WHEN EXISTS → 堵 INSERT OR REPLACE 绕过
)

# ⭐A3 硬规则:触发器**只做守卫**,不得承载业务计算。
# 允许:SELECT(只读存在性判定) + RAISE(ABORT)
# 禁止:INSERT / UPDATE / DELETE / REPLACE 任何表、给 NEW 赋值、算数量/余额/折算
FORBIDDEN_IN_TRIGGER_BODY = ('INSERT', 'UPDATE', 'DELETE', 'REPLACE')


def _strip_sql_literals(sql):
    """去掉单引号字符串字面量 —— 否则报错文案里的词会被误判成写操作。"""
    out, in_str = [], False
    i = 0
    while i < len(sql):
        ch = sql[i]
        if ch == "'":
            if in_str and i + 1 < len(sql) and sql[i + 1] == "'":
                out.append('  ')
                i += 2
                continue
            in_str = not in_str
            out.append(' ')
        else:
            out.append(' ' if in_str else ch)
        i += 1
    return ''.join(out)


def _trigger_body(sql):
    """取触发器体(BEGIN ... END 之间)。"""
    up = sql.upper()
    b = up.find('BEGIN')
    if b < 0:
        return sql
    e = up.rfind('END')
    if e <= b:
        return sql[b + 5:]
    return sql[b + 5:e]


def check_trigger_bodies(conn):
    """⭐A3 硬规则:触发器只做守卫,禁止承载业务计算。"""
    print('\n[4b] 触发器体白名单(A3:只允许 SELECT + RAISE(ABORT))')
    rows = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name='stock_ledger'"
    ).fetchall()
    if not rows:
        err('stock_ledger 上没有任何触发器(A3 失效)')
        return
    for r in rows:
        body = _strip_sql_literals(_trigger_body(r['sql'] or '')).upper()
        bad = [kw for kw in FORBIDDEN_IN_TRIGGER_BODY
               if any(tok == kw for tok in body.replace('(', ' ').replace(')', ' ').replace(',', ' ').split())]
        if bad:
            err(f'{r["name"]}: 触发器体内出现写关键字 {bad} —— 违反 A3「只做守卫」硬规则')
        elif 'NEW.' in body and 'SET NEW' in body:
            err(f'{r["name"]}: 触发器给 NEW 赋值 —— 违反 A3「只做守卫」硬规则')
        else:
            ok(f'{r["name"]}: 触发器体只读(SQL + RAISE),未承载业务计算')


# UNIQUE 约束:表 → (列元组, 约束名或 None)
EXPECTED_UNIQUES = {
    'warehouses': [('code',)],
    'product_stock': [('warehouse_id', 'product_id')],
    'stock_ledger': [('uniq_key',)],
    'stock_count_items': [('count_id', 'product_id')],
}

problems = []


def err(msg):
    problems.append(msg)
    print('  [FAIL] ' + msg)


def ok(msg):
    print('  [ok]   ' + msg)


def table_exists(conn, name):
    return conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def index_names(conn):
    return {r['name'] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'")}


def check_columns(conn, table, expected):
    rows = {r['name']: r for r in conn.execute(f'PRAGMA table_info({table})')}
    missing = [c for c, *_ in expected if c not in rows]
    if missing:
        err(f'{table}: 缺列 {missing}')
        return
    for name, typ, notnull, default in expected:
        r = rows[name]
        if typ.upper() not in (r['type'] or '').upper():
            err(f'{table}.{name}: 类型 {r["type"]} != 预期 {typ}')
        if notnull and not r['notnull']:
            # id INTEGER PRIMARY KEY 在 SQLite 里 notnull=0,属正常
            if not (name == 'id' and (r['type'] or '').upper() == 'INTEGER' and r['pk']):
                err(f'{table}.{name}: 缺 NOT NULL')
        if default is not None:
            actual = r['dflt_value']
            if actual is None:
                err(f'{table}.{name}: 缺 DEFAULT(预期 {default})')
            else:
                a = str(actual).strip().strip('"')
                if a != default:
                    err(f'{table}.{name}: DEFAULT {a!r} != 预期 {default!r}')


def check_uniques(conn, table):
    """UNIQUE 约束检测。

    走 PRAGMA index_list(table) → origin='u' 的才是真正的 UNIQUE 索引,
    再用 PRAGMA index_info 展开列。**不能靠 DDL 文本匹配** ——
    列内联 UNIQUE(code) 和表级 UNIQUE(code, x) 写法不同但语义相同。
    """
    found_sets = set()
    for r in conn.execute(f'PRAGMA index_list({table})'):
        if r['unique'] != 1:
            continue
        cols = [ci['name'] for ci in conn.execute(f'PRAGMA index_info({r["name"]})')]
        if cols:
            found_sets.add(tuple(cols))

    for want in EXPECTED_UNIQUES.get(table, []):
        if tuple(want) in found_sets:
            ok(f'{table}: UNIQUE({", ".join(want)}) 存在')
        else:
            err(f'{table}: 缺 UNIQUE({", ".join(want)}) (实际 UNIQUE 索引: {sorted(found_sets) or "无"})')


def check_fk(conn, table, expect_fk):
    """expect_fk: [(列, 目标表)]"""
    rows = list(conn.execute(f'PRAGMA foreign_key_list({table})'))
    got = {(r['from'], r['table']) for r in rows}
    for col, tgt in expect_fk:
        if (col, tgt) in got:
            ok(f'{table}: FK {col} → {tgt} 存在')
        else:
            err(f'{table}: 缺 FK {col} → {tgt} (实际 {sorted(got)})')


def check_triggers(conn):
    """⭐A3:流水只追加必须由 DB 层强制 —— 触发器缺失 = 手工 SQL 能改账。"""
    print('\n[4] 只追加触发器(A3)')
    for name in EXPECTED_TRIGGERS:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (name,)
        ).fetchone()
        if not row:
            err(f'缺触发器 {name}(stock_ledger 可被手工 SQL 改/删)')
            continue
        sql = (row['sql'] or '').upper()
        if 'RAISE' not in sql or 'ABORT' not in sql:
            err(f'{name}: 未用 RAISE(ABORT) 拦截(实际 {row["sql"]!r})')
        else:
            ok(f'触发器 {name} 已拦截')
    # ⚠️ 这里**不**试跑 UPDATE/DELETE 去验证触发器 —— 体检工具不碰业务数据。
    # 「触发器真的拦得住」由 tests/test_inventory_models.py 在临时库里验证。


def snapshot(conn):
    """表清单 + 每表行数。"""
    conn.row_factory = sqlite3.Row
    tables = [r['name'] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    counts = {}
    for t in tables:
        try:
            counts[t] = conn.execute(f'SELECT COUNT(*) n FROM "{t}"').fetchone()['n']
        except Exception as e:
            counts[t] = f'ERR:{e}'
    return tables, counts


def run_idempotency(src_db):
    """复制库 → 对副本连跑两次 init_db() → 比对。"""
    print('\n[4] init_db() 幂等性验证(在副本上进行,不碰生产库)')
    tmpdir = tempfile.mkdtemp(prefix='stock_schema_')
    tmp_db = os.path.join(tmpdir, 'idem_test.db')
    shutil.copy2(src_db, tmp_db)

    before_tables, before_counts = snapshot(sqlite3.connect(tmp_db))

    os.environ['WORKLOG_DB'] = tmp_db
    for m in list(sys.modules):
        if m.startswith('models'):
            del sys.modules[m]
    from models._init import init_db
    for i in (1, 2):
        init_db()
        print(f'  init_db() 第 {i} 次执行完成')

    conn = sqlite3.connect(tmp_db)
    conn.row_factory = sqlite3.Row
    after_tables, after_counts = snapshot(conn)

    if before_tables == after_tables:
        ok(f'表清单不变({len(after_tables)} 张)')
    else:
        err(f'表清单变了: +{set(after_tables) - set(before_tables)} -{set(before_tables) - set(after_tables)}')

    diffs = []
    for t in after_tables:
        b, a = before_counts.get(t), after_counts.get(t)
        if b != a:
            diffs.append(f'{t}: {b} → {a}')
    if diffs:
        err('行数被改动了: ' + '; '.join(diffs))
    else:
        ok('所有表行数不变(重复 init_db 不改数据)')

    conn.close()
    os.environ.pop('WORKLOG_DB', None)
    shutil.rmtree(tmpdir, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'worklog.db'))
    ap.add_argument('--idempotent', action='store_true', help='额外跑 init_db() 幂等性验证')
    args = ap.parse_args()

    db = os.path.abspath(args.db)
    if not os.path.exists(db):
        print(f'库不存在: {db}')
        return 2

    print(f'库存表结构体检: {db}\n')
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row

    print('[1] 七张库存表 + 列定义')
    for table, expected in EXPECTED_TABLES.items():
        if not table_exists(conn, table):
            err(f'缺表 {table}')
            continue
        check_columns(conn, table, expected)
    print('  (无 FAIL 即全部通过)')

    print('\n[2] UNIQUE 约束')
    for table in EXPECTED_TABLES:
        if table_exists(conn, table):
            check_uniques(conn, table)

    print('\n[3] 外键(阶段 1.6:B 方案 —— 5 张库存表全部补齐 FK)')
    # ⭐2026-11-16 阶段 1.6:原来这里只查 3 条(product_stock 2 + stock_count_items 1),
    #   漏了 stock_ledger / stock_postings / stock_posting_skips / stock_counts 的 5 条 → 体检形同虚设。
    check_fk(conn, 'product_stock', [('warehouse_id', 'warehouses'), ('product_id', 'product')])
    check_fk(conn, 'stock_ledger', [('warehouse_id', 'warehouses'), ('posting_id', 'stock_postings')])
    check_fk(conn, 'stock_postings', [('warehouse_id', 'warehouses')])
    check_fk(conn, 'stock_posting_skips', [('posting_id', 'stock_postings')])
    check_fk(conn, 'stock_counts', [('warehouse_id', 'warehouses')])
    check_fk(conn, 'stock_count_items', [('count_id', 'stock_counts')])

    print('\n[4] 索引')
    have = index_names(conn)
    for idx in EXPECTED_INDEXES:
        if idx in have:
            ok(f'索引 {idx}')
        else:
            err(f'缺索引 {idx}')

    check_triggers(conn)
    check_trigger_bodies(conn)

    print('\n[5] 仓库种子行')
    rows = list(conn.execute('SELECT * FROM warehouses'))
    if not rows:
        err('warehouses 无种子行')
    else:
        for r in rows:
            print(f'  仓库 id={r["id"]} code={r["code"]} name={r["name"]} '
                  f'is_default={r["is_default"]} status={r["status"]}')
        dflt = [r for r in rows if r['is_default'] == 1 and r['status'] == 1]
        if len(dflt) != 1:
            err(f'默认仓数量 {len(dflt)} != 1')
        else:
            ok(f'默认仓唯一: {dflt[0]["name"]}')

    print('\n[6] 三张订单表的 warehouse_id')
    for t in ORDER_TABLES:
        if not table_exists(conn, t):
            err(f'缺表 {t}')
            continue
        cols = {r['name']: r for r in conn.execute(f'PRAGMA table_info({t})')}
        if 'warehouse_id' not in cols:
            err(f'{t}: 缺 warehouse_id')
            continue
        r = cols['warehouse_id']
        if not r['notnull']:
            err(f'{t}.warehouse_id 缺 NOT NULL')
        if str(r['dflt_value']) != '1':
            err(f'{t}.warehouse_id DEFAULT {r["dflt_value"]!r} != 1')
        dist = list(conn.execute(
            f'SELECT warehouse_id, COUNT(*) n FROM {t} GROUP BY warehouse_id'))
        bad = [dict(d) for d in dist if d['warehouse_id'] != 1]
        if bad:
            err(f'{t}: 存在非默认仓订单 {bad}')
        else:
            ok(f'{t}: warehouse_id 全为 1(共 {dist[0]["n"]} 张单)')

    conn.close()

    if args.idempotent:
        run_idempotency(db)

    print('\n' + '=' * 60)
    if problems:
        print(f'体检未通过:{len(problems)} 个问题')
        for p in problems:
            print('  - ' + p)
        return 1
    print('体检全部通过')
    return 0


if __name__ == '__main__':
    sys.exit(main())
