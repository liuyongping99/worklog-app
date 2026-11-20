# -*- coding: utf-8 -*-
"""WAL 安全在线备份（下游快照半角化前）。"""
import os
import sqlite3
from datetime import datetime

SRC = r"D:\WORKLOG-APP\worklog.db"
BAK_DIR = r"D:\BAK"
os.makedirs(BAK_DIR, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
dst = os.path.join(BAK_DIR, "worklog_%s.db" % stamp)

s = sqlite3.connect(SRC)
b = sqlite3.connect(dst)
try:
    s.backup(b)
finally:
    b.close()
    s.close()

a = sqlite3.connect(SRC)
c = sqlite3.connect(dst)
tables = [r[0] for r in a.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
diff = [(t, a.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0],
         c.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]) for t in tables]
diff = [d for d in diff if d[1] != d[2]]
print("BACKUP:", dst)
print("SIZE:", os.path.getsize(dst))
print("TABLES:", len(tables), "COUNT_DIFF:", diff)
print("INTEGRITY:", a.execute("PRAGMA integrity_check").fetchone()[0], "/", c.execute("PRAGMA integrity_check").fetchone()[0])
print("FK:", a.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0], "/", c.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])
a.close()
c.close()
