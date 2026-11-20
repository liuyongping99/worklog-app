# -*- coding: utf-8 -*-
"""防潮珠：WAL 在线备份 + 内存副本演练插入（不碰生产库）。"""
import sqlite3
import os
import sys
from datetime import datetime
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_fangzhuzhu import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 54

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
bak = os.environ.get("FZ_BACKUP") or r"D:\BAK\worklog_%s.db" % stamp
if os.environ.get("FZ_BACKUP"):
    print("REUSE BACKUP:", bak, os.path.getsize(bak), "B")
else:
    src = sqlite3.connect(DB)
    dst = sqlite3.connect(bak)
    src.backup(dst)
    dst.close()
    s = sqlite3.connect(DB)
    tabs = [r[0] for r in s.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    d = 0
    for t in tabs:
        a = s.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
        cc = sqlite3.connect(bak).execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
        if a != cc:
            print("  TABLE DIFF", t, a, cc)
            d += 1
    print("BACKUP:", bak, os.path.getsize(bak), "B, table diffs=", d,
          "integrity=", sqlite3.connect(bak).execute("PRAGMA integrity_check").fetchone()[0])
    s.close()
b = sqlite3.connect(bak)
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
    if "（" in spec or "）" in spec:
        print("FAIL FW bracket", code); sys.exit(2)
if cur.execute("SELECT COUNT(*) FROM product WHERE weight_category_id IS NOT NULL").fetchone()[0] != 0:
    print("FAIL weight_category_id non-null"); sys.exit(2)


def norm(n):
    return (n or "").replace(" ", "").replace("\u3000", "")


def hit(conn):
    exact, nm = {}, {}
    for code, name, spec in conn.execute(
            "SELECT product_code, product_name, specification FROM product ORDER BY product_id"):
        code = code or ""
        if not code:
            continue
        name, spec = name or "", spec or ""
        exact.setdefault((name, spec), code)
        nm.setdefault((norm(name), spec), code)

    def match(name, spec):
        if not name:
            return ""
        spec = (spec or "").strip()
        code = exact.get((name, spec)) or exact.get((name, ""))
        if code:
            return code
        if spec:
            code = nm.get((norm(name), spec)) or nm.get((norm(name), ""))
            if code:
                return code
        return ""

    out = {}
    for tbl in ("shipping_records", "inbound_records", "loading_order_records"):
        n = sum(1 for nm2, sp in conn.execute(
            "SELECT product_name, specification FROM %s" % tbl) if match(nm2, sp))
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
    # r[5]=基本单位 -> base_unit; r[6]=辅助单位文本(1件/1件=5000包) -> aux_unit（历史同构先例）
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
