# -*- coding: utf-8 -*-
"""环保潜水料：WAL 在线备份 + 内存演练插入（不碰生产库）。"""
import sqlite3
import os
import sys
from datetime import datetime
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_huanbao import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 174

# 1) 在线备份
stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
bak = r"D:\BAK\worklog_%s.db" % stamp
src = sqlite3.connect(DB)
dst = sqlite3.connect(bak)
src.backup(dst)
dst.close()

# 校验备份
b = sqlite3.connect(bak)
s = sqlite3.connect(DB)
tabs = [r[0] for r in s.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
d = 0
for t in tabs:
    a = s.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    c = b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if a != c:
        print("  TABLE DIFF", t, a, c)
        d += 1
print("BACKUP:", bak, os.path.getsize(bak), "B, table diffs=", d,
      "integrity=", b.execute("PRAGMA integrity_check").fetchone()[0])
s.close()

# 2) 内存演练
mem = sqlite3.connect(":memory:")
b.backup(mem)
b.close()
cur = mem.cursor()
cur.execute("PRAGMA foreign_keys=OFF")
cur.execute("BEGIN IMMEDIATE")

if cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0] != 0:
    print("FAIL node not empty"); sys.exit(2)
for r in ROWS:
    code, name, spec = r[1], r[2], r[3]
    if cur.execute("SELECT 1 FROM product WHERE product_code=?", (code,)).fetchone():
        print("FAIL code", code); sys.exit(2)
    if cur.execute("SELECT 1 FROM product WHERE product_name=? AND specification=?", (name, spec)).fetchone():
        print("FAIL namespec", code); sys.exit(2)

# 下游命中基线函数
def code_lookup(conn):
    m = {}
    for p_id, nm, sp, code in conn.execute(
            "SELECT product_id, product_name, COALESCE(specification,''), product_code FROM product"):
        key = (nm.replace(" ", ""), sp)
        m.setdefault(key, code)
    return m

def norm(n):
    return n.replace(" ", "")

def hit(conn):
    m = code_lookup(conn)
    out = {}
    for tbl in ("shipping_records", "inbound_records", "loading_order_records"):
        n = 0
        for nm, sp in conn.execute(
                "SELECT product_name, COALESCE(specification,'') FROM %s" % tbl):
            k = (norm(nm or ""), sp or "")
            if k in m:
                n += 1
        out[tbl] = n
    return out

base = hit(mem)

start = cur.execute("SELECT MAX(product_id) FROM product").fetchone()[0] + 1
SQL = ("INSERT INTO product "
       "(product_id, product_code, product_name, category_id, specification, model, "
       " base_unit, aux_unit, conversion_rate, stock_quantity, aux_quantity, "
       " barcode, cost_price, preset_price, status) "
       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
for i, r in enumerate(ROWS):
    cur.execute(SQL, (start + i, r[1], r[2], CAT, r[3], r[4], r[5], r[6],
                      None, r[7], r[8], None, None, None, 1))
after = hit(mem)
print("DRILL ids=", start, "..", start + len(ROWS) - 1)
print("HIT before=", base)
print("HIT after =", after)
print("HIT delta =", {k: after[k] - base[k] for k in base})
print("node count=", mem.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0])
print("total=", mem.execute("SELECT COUNT(*) FROM product").fetchone()[0],
      "codes=", mem.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("integrity=", mem.execute("PRAGMA integrity_check").fetchone()[0])
print("DRILL OK")
