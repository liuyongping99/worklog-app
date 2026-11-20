# -*- coding: utf-8 -*-
"""写入：B白 节点增量 —— 跳过 11 条重复，只插编号 02040112 一条。"""
import sqlite3
import sys
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_bbai import EXISTING, NEW

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 116


def fail(msg):
    print("FAIL:", msg)
    sys.exit(2)


con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()
cur.execute("PRAGMA foreign_keys=OFF")
cur.execute("BEGIN IMMEDIATE")

# 重复项仍在库且一致 → 跳过（不更新、不覆盖）
for line, code, name, spec in EXISTING:
    row = cur.execute(
        "SELECT product_name,specification FROM product WHERE product_code=? AND category_id=?",
        (code, CAT)).fetchone()
    if not row or row[0] != name or row[1] != spec:
        cur.execute("ROLLBACK"); fail("dup mismatch " + code)

for r in NEW:
    line, code, name, spec = r[0], r[1], r[2], r[3]
    if cur.execute("SELECT 1 FROM product WHERE product_code=?", (code,)).fetchone():
        cur.execute("ROLLBACK"); fail("code exists " + code)
    if cur.execute("SELECT 1 FROM product WHERE product_name=? AND specification=?",
                   (name, spec)).fetchone():
        cur.execute("ROLLBACK"); fail("namespec exists " + code)
    if "（" in spec or "）" in spec or "（" in r[4] or "）" in r[4]:
        cur.execute("ROLLBACK"); fail("FW bracket " + code)
if cur.execute("SELECT COUNT(*) FROM product WHERE weight_category_id IS NOT NULL").fetchone()[0] != 0:
    cur.execute("ROLLBACK"); fail("weight_category_id non-null")
if cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] != 11:
    cur.execute("ROLLBACK"); fail("node count != 11")

start = cur.execute("SELECT MAX(product_id) FROM product").fetchone()[0] + 1
SQL = ("INSERT INTO product "
       "(product_id, product_code, product_name, category_id, specification, model, "
       " base_unit, aux_unit, conversion_rate, stock_quantity, aux_quantity, "
       " barcode, cost_price, preset_price, status) "
       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
rc = 0
for i, r in enumerate(NEW):
    cur.execute(SQL, (start + i, r[1], r[2], CAT, r[3], r[4], r[5], r[6],
                      None, r[7], r[8], None, None, None, 1))
    rc += 1
if rc != 1:
    cur.execute("ROLLBACK"); fail("rowcount=%d" % rc)
if cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] != 12:
    cur.execute("ROLLBACK"); fail("node count != 12")
total = cur.execute("SELECT COUNT(*) FROM product").fetchone()[0]
codes = cur.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0]
if total != 1769 or codes != 1769:
    cur.execute("ROLLBACK"); fail("total=%d codes=%d" % (total, codes))

cur.execute("COMMIT")
con.close()
print("COMMITTED rows=", rc, "ids=", start, "..", start + rc - 1)
print("SKIPPED dups=", len(EXISTING))
print("total=", total, "unique codes=", codes)
