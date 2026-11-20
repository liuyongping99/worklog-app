# -*- coding: utf-8 -*-
"""修复「悬空外键」:FK 指向一张**不存在的表** → 该表无法 INSERT。

2026-11-17 发现(阶段 3 测试时撞出来的):
    生产库 `product` 表带一条外键
        weight_category_id → product_weight_categories(id) ON DELETE SET NULL
    而 `product_weight_categories` 这张表**在整个代码库里根本不存在**
    (grep 全库零命中;当前 models/_init.py 的 product DDL 里也没有这条 FK)。
    → `PRAGMA foreign_keys=ON` 下,`INSERT INTO product` 直接报
      `no such table: main.product_weight_categories`
    → 也就是说「产品管理」页新增商品这条路径**当前就是坏的**。

⚠️ **根因与阶段 1.6 那三个 bug 同一类**:存量库结构与当前 DDL 漂移。
   阶段 1.6 是「全新库缺列」(老库多、代码少),这次是反过来:
   老库**多**了一条指向空表的 FK,而代码早已不认这个表。

    `CREATE TABLE IF NOT EXISTS` 对已存在的表**不会重建** →
    老库里那条 FK 一直躺着,谁也看不出来(只有真的往 product 插行才会炸)。

修法(本脚本做的):
    重建该表,**逐列逐行原样搬运**,只把「父表不存在」的 FK 子句摘掉;
    索引、触发器、行数、AUTOINCREMENT 计数全部复原。
    ⚠️ **列本身保留**(weight_category_id 全代码库零引用,但删列是另一件事,
       不在本次范围;先只摘 FK,把「插不进去」这个硬伤解掉)。

用法:
    python tools/fix_product_dangling_fk.py            # 演练(默认,不落库)
    python tools/fix_product_dangling_fk.py --apply    # 真改

⚠️ 落库前请先备份(脚本会打印该命令):
    python D:\\BAK\\_backup_now.py pre_fix_product_dangling_fk
"""
import argparse
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB = os.path.join(ROOT, 'worklog.db')

# 表级:FOREIGN KEY (col, ...) REFERENCES parent(...)
_RE_TBL_FK = re.compile(
    r',?\s*FOREIGN\s+KEY\s*\([^)]*\)\s*REFERENCES\s+"?([A-Za-z_][A-Za-z0-9_]*)"?\s*\([^)]*\)'
    r'(?:\s+ON\s+DELETE\s+[A-Za-z ]+)?'
    r'(?:\s+ON\s+UPDATE\s+[A-Za-z ]+)?',
    re.I)
# 列级:col TYPE REFERENCES parent(...) ON DELETE ...
_RE_COL_REF = re.compile(
    r'\s+REFERENCES\s+"?([A-Za-z_][A-Za-z0-9_]*)"?\s*\([^)]*\)'
    r'(?:\s+ON\s+DELETE\s+[A-Za-z ]+)?'
    r'(?:\s+ON\s+UPDATE\s+[A-Za-z ]+)?',
    re.I)


def _existing_tables(conn):
    return {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}


def _strip_dangling_fks(ddl, tables):
    """把「父表不存在」的 FK 子句从 DDL 里摘掉,返回 (新 DDL, 被摘掉的父表名列表)。"""
    dropped = []

    def _tbl_sub(m):
        parent = m.group(1)
        if parent.lower() in tables:
            return m.group(0)
        dropped.append(parent)
        return ''

    def _col_sub(m):
        parent = m.group(1)
        if parent.lower() in tables:
            return m.group(0)
        dropped.append(parent)
        return ''

    new = _RE_TBL_FK.sub(_tbl_sub, ddl)
    new = _RE_COL_REF.sub(_col_sub, new)
    # 摘完可能留下多余逗号 / 尾逗号
    new = re.sub(r',(\s*\))', r'\1', new)          # "(...,\n)" → "(...\n)"
    new = re.sub(r',\s*,', ',', new)
    return new, dropped


def _find_dangling(conn):
    """找出会让本表无法 INSERT 的「悬空 FK」。"""
    tables = _existing_tables(conn)
    lower = {t.lower() for t in tables}
    hits = []
    for r in conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL").fetchall():
        tname = r['name']
        for fk in conn.execute(f'PRAGMA foreign_key_list("{tname}")').fetchall():
            parent = fk['table']
            if parent.lower() not in lower:
                hits.append({
                    'table': tname,
                    'column': fk['from'],
                    'parent': parent,
                })
    return hits


def _rebuild(conn, table, apply_):
    """重建表:摘掉悬空 FK,数据 / 索引 / 触发器 / 行数全部复原。"""
    ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0]
    cols = [r['name'] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()]
    indexes = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL",
        (table,)).fetchall()
    triggers = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,)).fetchall()
    n_rows = conn.execute(f'SELECT COUNT(*) n FROM "{table}"').fetchone()[0]
    seq = None
    try:
        seq = conn.execute(
            'SELECT seq FROM sqlite_sequence WHERE name = ?', (table,)).fetchone()[0]
    except Exception:
        pass

    tables = _existing_tables(conn)
    lower = {t.lower() for t in tables}
    new_ddl, dropped = _strip_dangling_fks(ddl, tables)

    print(f'  表 {table}: {len(cols)} 列 / {n_rows} 行 / {len(indexes)} 索引 / {len(triggers)} 触发器')
    print(f'  摘掉的 FK 父表: {dropped or "(无)"}')

    if not apply_:
        print('  [演练] 不落库。')
        return False

    tmp = f'{table}__fkfix_new'
    conn.execute('PRAGMA foreign_keys = OFF')
    # legacy_alter_table=ON:RENAME 时**不改写其它表里指向本表的 FK**。
    # (默认 3.25+ 会把 product_stock 的 FK 指向一起改名 → 反而把别的表搞坏)
    conn.execute('PRAGMA legacy_alter_table = ON')
    try:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute(f'DROP TABLE IF EXISTS "{tmp}"')
        conn.execute(new_ddl.replace(f'CREATE TABLE {table}', f'CREATE TABLE "{tmp}"', 1))
        collist = ', '.join(f'"{c}"' for c in cols)
        conn.execute(f'INSERT INTO "{tmp}" ({collist}) SELECT {collist} FROM "{table}"')
        conn.execute(f'DROP TABLE "{table}"')          # 顺带释放旧索引 / 触发器的名字
        conn.execute(f'ALTER TABLE "{tmp}" RENAME TO "{table}"')
        for idx in indexes:
            conn.execute(idx['sql'])
        for trg in triggers:
            conn.execute(trg['sql'])
        if seq is not None:
            # ⚠️ sqlite_sequence **没有** UNIQUE 约束(name 列不是主键)→
            #    `ON CONFLICT(name) DO UPDATE` 会报
            #    "ON CONFLICT clause does not match any PRIMARY KEY or UNIQUE constraint"。
            #    只能 UPDATE + 条件 INSERT。
            cur = conn.execute('UPDATE sqlite_sequence SET seq = ? WHERE name = ?',
                               (seq, table))
            if cur.rowcount == 0:
                conn.execute('INSERT INTO sqlite_sequence (name, seq) VALUES (?, ?)',
                             (table, seq))
        conn.execute('COMMIT')
    except Exception:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.execute('PRAGMA legacy_alter_table = OFF')
        conn.execute('PRAGMA foreign_keys = ON')
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=DEFAULT_DB)
    ap.add_argument('--apply', action='store_true', help='真改(默认演练)')
    args = ap.parse_args()

    db = args.db
    if not os.path.exists(db):
        print(f'找不到数据库: {db}')
        return 2

    conn = sqlite3.connect(db, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        print('=' * 68)
        print('悬空外键体检 / 修复')
        print('=' * 68)
        print(f'数据库: {db}')

        hits = _find_dangling(conn)
        if not hits:
            print('\n✅ 没有悬空外键,无需处理。')
            return 0

        print('\n发现悬空外键:')
        for h in hits:
            print(f"  ❌ {h['table']}.{h['column']} → {h['parent']}(该表不存在)")

        tables = sorted({h['table'] for h in hits})
        print()
        if not args.apply:
            print('⚠️ 演练模式:以上问题**不会**被修改。')
            print('   落库前请先备份:')
            print('     python D:\\BAK\\_backup_now.py pre_fix_product_dangling_fk')
            print('   真改: python tools/fix_product_dangling_fk.py --apply')
            return 1

        for t in tables:
            print(f'\n--- 重建 {t} ---')
            _rebuild(conn, t, True)

        print('\n--- 复核 ---')
        left = _find_dangling(conn)
        print(f'  悬空外键: {len(left)} 条' + (' ✅' if not left else ' ❌'))
        for t in tables:
            n = conn.execute(f'SELECT COUNT(*) n FROM "{t}"').fetchone()[0]
            idx = conn.execute(
                "SELECT COUNT(*) n FROM sqlite_master WHERE type='index' AND tbl_name=?",
                (t,)).fetchone()[0]
            trg = conn.execute(
                "SELECT COUNT(*) n FROM sqlite_master WHERE type='trigger' AND tbl_name=?",
                (t,)).fetchone()[0]
            print(f'  {t}: {n} 行 / {idx} 索引 / {trg} 触发器')
        viol = conn.execute('PRAGMA foreign_key_check').fetchall()
        print(f'  外键自检: {len(viol)} 条违规' + (' ✅' if not viol else ' ❌'))
    finally:
        conn.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
