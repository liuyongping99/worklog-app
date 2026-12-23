# -*- coding: utf-8 -*-
"""只读对账脚本：docs/guide/database.md 的快照 vs worklog.db 实测（不写任何文件）。"""
import re
import sqlite3
from pathlib import Path

ROOT = Path('D:/WORKLOG-APP')
doc = (ROOT / 'docs/guide/database.md').read_text(encoding='utf-8')
lines = doc.splitlines()

con = sqlite3.connect('file:D:/WORKLOG-APP/worklog.db?mode=ro', uri=True)
tables = [r[0] for r in con.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
actual = {}
for t in tables:
    n = con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
    cols = [r[1] for r in con.execute(f'PRAGMA table_info("{t}")')]
    fks = [(r[2], r[3], r[4]) for r in con.execute(f'PRAGMA foreign_key_list("{t}")')]
    idx = [(r[1], bool(r[2]), r[3]) for r in con.execute(f'PRAGMA index_list("{t}")')]
    actual[t] = dict(rows=n, cols=cols, fks=fks, idx=idx)

# 1. 文档里的行数：两种写法
doc_rows = {}
cur = None
for ln in lines:
    m = re.match(r'^###\s+`?([a-zA-Z_][a-zA-Z0-9_]*)`?', ln)
    if m:
        cur = m.group(1)
    m2 = re.search(r'\*\*行数\*\*：\s*([\d,]+)', ln)
    if m2 and cur:
        doc_rows[cur] = int(m2.group(1).replace(',', ''))
    if ln.startswith('|'):
        cells = [c.strip() for c in ln.strip('|').split('|')]
        if cells and re.fullmatch(r'`[a-z_][a-z0-9_]*`', cells[0]):
            name = cells[0].strip('`')
            nums = [c for c in cells[1:] if re.fullmatch(r'[\d,]+', c)]
            if len(nums) == 1:
                doc_rows[name] = int(nums[0].replace(',', ''))

bad = []
for t, v in sorted(doc_rows.items()):
    if t not in actual:
        bad.append((t, v, 'TABLE MISSING IN DB'))
    elif actual[t]['rows'] != v:
        bad.append((t, v, actual[t]['rows']))
print('=== 行数快照对比 ===')
print('documented:', len(doc_rows), 'mismatched:', len(bad))
for x in bad:
    print('  ', x)

# 2. 表集合
doc_tables = set(re.findall(r'`([a-z_][a-z0-9_]*)`', doc))
extra = sorted(doc_tables - set(actual))
missing = sorted(set(actual) - doc_tables)
print('\n=== 表集合 ===')
print('actual tables:', len(actual), 'mentioned in doc:', len(doc_tables & set(actual)))
print('in DB not in doc:', missing)
print('in doc not in DB (可能是字段名/配置名):', extra[:40])

# 3. 列集合：实际列是否在文档全文出现
print('\n=== 列覆盖（实际有、文档全文未出现）===')
for t in tables:
    unknown = [c for c in actual[t]['cols'] if c not in doc]
    if unknown:
        print(' ', t, ':', unknown)

# 4. 结构汇总
explicit = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
auto = sum(1 for t in tables for i in actual[t]['idx'] if i[0].startswith('sqlite_autoindex'))
views = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0]
print('\n=== 结构汇总 ===')
print('tables', len(tables), 'explicit_index', explicit, 'autoindex', auto,
      'total_index', explicit + auto, 'views', views,
      'user_version', con.execute('PRAGMA user_version').fetchone()[0])
# ⚠️ 这里原来把期望值写死成 (50, 67, 0) —— 索引一变就永远报 DRIFT，
#    等于一个「永远红的检查」。改成**从文档文首解析实际声明**再比对（2026-12-23）。
m = re.search(r'\*\*(\d+) 张表\*\*.*?\*\*(\d+) 个索引\*\*（(\d+) 显式 \+ (\d+) 个', doc, re.S)
if m:
    d_tables, d_total, d_expl, d_auto = (int(m.group(1)), int(m.group(2)),
                                          int(m.group(3)), int(m.group(4)))
    m2 = re.search(r'\*\*(\d+) 个视图\*\*', doc)
    d_views = int(m2.group(1)) if m2 else -1
    same = (d_tables, d_total, d_expl, d_auto, d_views) == \
           (len(tables), explicit + auto, explicit, auto, views)
    print(f'doc header says {d_tables}/{d_total}({d_expl}+{d_auto})/{d_views} ->',
          'OK' if same else 'DRIFT')
else:
    print('doc header 解析失败（表数 / 索引数 / 视图数写在哪？）-> DRIFT')

# 5. 三套图片表 source 分布
print('\n=== source 分布 ===')
for t in ('shipping_images', 'inbound_images', 'loading_order_images'):
    print(' ', t, con.execute(f'SELECT source, COUNT(*) FROM {t} GROUP BY source ORDER BY source').fetchall())

# 6. 三套订单行数交叉验证（文档 §1 汇总行）
print('\n=== §1 汇总 ===')
for grp in ('shipping', 'inbound', 'loading'):
    names = ('loading_orders', 'loading_order_records', 'loading_order_images') if grp == 'loading' \
        else (f'{grp}_orders', f'{grp}_records', f'{grp}_images')
    print(' ', grp, [actual[t]['rows'] for t in names])

# 7. 文档里声明的刷新脚本是否真的存在（2026-12-11 修正路径：这些脚本都在 scratchtools/）
for p in ('scratchtools/_refresh_database_md_rows.py',
          'scratchtools/_audit_claude_md.py'):
    print('\n刷新脚本存在:', p, (ROOT / p).is_file())
