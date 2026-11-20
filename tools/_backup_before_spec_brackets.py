# -*- coding: utf-8 -*-
"""WAL 安全在线备份：sqlite3.Connection.backup() 到 D:\BAK。"""
import os
import sqlite3
from datetime import datetime

SRC = r"D:\WORKLOG-APP\worklog.db"
BAK_DIR = r"D:\BAK"

os.makedirs(BAK_DIR, exist_ok=True)
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
dst = os.path.join(BAK_DIR, "worklog_%s.db" % stamp)

src = sqlite3.connect(SRC)
bak = sqlite3.connect(dst)
try:
    src.backup(bak)
    bak.commit()
finally:
    bak.close()
    src.close()

# 校验：行数 + 完整性
a = sqlite3.connect(SRC)
b = sqlite3.connect(dst)
tables = [
    r[0]
    for r in a.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
]
diff = []
for t in tables:
    ca = a.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
    cb = b.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
    if ca != cb:
        diff.append((t, ca, cb))
ia = a.execute("PRAGMA integrity_check").fetchone()[0]
ib = b.execute("PRAGMA integrity_check").fetchone()[0]
fa = a.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0]
fb = b.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0]
print("BACKUP:", dst)
print("SIZE:", os.path.getsize(dst))
print("TABLES:", len(tables), "COUNT_DIFF:", diff)
print("INTEGRITY src/bak:", ia, "/", ib)
print("FK_VIOLATIONS src/bak:", fa, "/", fb)
a.close()
b.close()
