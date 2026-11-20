# -*- coding: utf-8 -*-
"""胶骨：WAL 在线备份 + 内存演练插入（不碰生产库）。"""
import sqlite3
import os
import sys
from datetime import datetime
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_jiaogu import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 75

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
bak = r"D:\BAK\worklog_%s.db" % stamp
src = sqlite3.connect(DB)
dst = sqlite3.connect(bak)
src.backup(dst)
dst.close()
b = sqlite3.connect(bak)
s = sqlite3.connect(DB)
tabs = [r[0] for r in s.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
d = 0
for t in tabs:
    a = s.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    cc = b.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
    if a != cc:
        print("  TABLE DIFF", t, a, cc)
        d += 1
print("BACKUP:", bak, os.path.getsize(bak), "B, table diffs=", d,
      "integrity=", b.execute("PRAGMA integrity_check").fetchone()[0])
s.close()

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


def norm(n):
    return (n or "").replace(" ", "")


def hit(conn):
    m = {}
    for nm, sp, code in conn.execute(
            "SELECT product_name, COALESCE(specification,''), product_code FROM product"):
        m.setdefault((norm(nm), sp), code)
    out = {}
    for tbl in ("shipping_records", "inbound_records", "loading_order_records"):
        n = 0
        for nm, sp in conn.execute("SELECT product_name, COALESCE(specification,'') FROM %s" % tbl):
            if (norm(nm), sp or "") in m:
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
    # r[5]=基本单位(扎/包/kg) -> base_unit; r[6]=基本码数文本(1扎/1包/1kg) -> aux_unit
    # 历史先例：中格纸 base_unit=扎/aux_unit=1扎；进口新闻纸 base_unit=kg/aux_unit=1kg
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
