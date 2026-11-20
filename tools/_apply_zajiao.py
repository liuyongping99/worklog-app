# -*- coding: utf-8 -*-
"""杂胶：备份内存演练通过后，单事务写入 2 条新增商品（显式 id 清单 + 双断言）。"""
import sqlite3
import os
import sys
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_zajiao import EXISTING, NEW

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 26
BAK = os.environ.get("ZAJIAO_BACKUP")
if not BAK or not os.path.exists(BAK):
    print("FAIL backup not set/exists:", BAK); sys.exit(2)

# 显式 id 清单（演练已确认 MAX+1 = 2124）
IDS = [2124, 2125]
assert len(IDS) == len(NEW)

conn = sqlite3.connect(DB)
cur = conn.cursor()
cur.execute("PRAGMA foreign_keys=OFF")
cur.execute("BEGIN IMMEDIATE")

# 写入前断言
total_before = cur.execute("SELECT COUNT(*) FROM product").fetchone()[0]
if total_before != 1769:
    print("FAIL total before != 1769:", total_before); sys.exit(2)
node_before = cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0]
if node_before != 60:
    print("FAIL node before != 60:", node_before); sys.exit(2)
for line, code, name, spec in EXISTING:
    row = cur.execute(
        "SELECT product_name,specification FROM product WHERE product_code=? AND category_id=?",
        (code, CAT)).fetchone()
    if not row or row[0] != name or row[1] != spec:
        print("FAIL dup changed before write:", line, code, row); sys.exit(2)
for r in NEW:
    if cur.execute("SELECT 1 FROM product WHERE product_code=?", (r[1],)).fetchone():
        print("FAIL new code exists before write:", r[1]); sys.exit(2)
for pid in IDS:
    if cur.execute("SELECT 1 FROM product WHERE product_id=?", (pid,)).fetchone():
        print("FAIL id exists before write:", pid); sys.exit(2)

SQL = ("INSERT INTO product "
       "(product_id, product_code, product_name, category_id, specification, model, "
       " base_unit, aux_unit, conversion_rate, stock_quantity, aux_quantity, "
       " barcode, cost_price, preset_price, status) "
       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
written = 0
for pid, r in zip(IDS, NEW):
    cur.execute(SQL, (pid, r[1], r[2], CAT, r[3], r[4], r[5], r[6],
                      None, r[7], r[8], None, None, None, 1))
    written += cur.rowcount

# 写入后断言
rc = written
assert rc == len(NEW), "rowcount %d != %d" % (rc, len(NEW))
total_after = cur.execute("SELECT COUNT(*) FROM product").fetchone()[0]
node_after = cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0]
if total_after != total_before + len(NEW) or node_after != node_before + len(NEW):
    print("FAIL count after:", total_after, node_after); sys.exit(2)
codes = cur.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0]
if codes != total_after:
    print("FAIL duplicate codes after:", codes, total_after); sys.exit(2)
print("WRITE ids=", IDS, "rowcount=", rc, "total=", total_after, "node=", node_after)
conn.commit()
print("COMMIT OK, integrity=", cur.execute("PRAGMA integrity_check").fetchone()[0])
conn.close()
