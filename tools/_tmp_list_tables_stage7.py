# -*- coding: utf-8 -*-
"""阶段 7 收尾核对 · 一次性脚本（只读）：列出生产库全部表 + 各表行数。

用途：核对 CLAUDE.md「数据库（N 张业务表）」这个口径。
跑法：cd D:\\worklog-app && python tools\\_tmp_list_tables_stage7.py

⚠️ 按 CLAUDE.md「商品档案批量维护 SOP」F 节：一次性脚本留在 tools/ 作审计凭证，不删除。
"""
import sqlite3
import time

DB = r'D:\worklog-app\worklog.db'

conn = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
names = [r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='table' "
    "AND name NOT LIKE 'sqlite_%' ORDER BY name").fetchall()]
print('总表数（不含 sqlite_sequence）:', len(names))
for n in names:
    try:
        c = conn.execute('SELECT COUNT(*) FROM "%s"' % n).fetchone()[0]
    except Exception as exc:
        c = 'ERR:%s' % exc
    print('  %-32s %s' % (n, c))
conn.close()
print('now', time.strftime('%Y-%m-%d %H:%M:%S'))
