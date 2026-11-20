# -*- coding: utf-8 -*-
"""胶通：WAL 在线备份 + 内存副本演练（节点空，15 条全新增）。"""
import sqlite3
import os
import sys
from datetime import datetime
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_jiaotong import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 76

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
bak = os.environ.get("JIAOTONG_BACKUP") or r"D:\BAK\worklog_%s.db" % stamp
if os.environ.get("JIAOTONG_BACKUP"):
    print("REUSE BACKUP:", bak, os.path.getsize(bak), "B")
else:
    src = sqlite3.connect(DB)
    dst = sqlite3.connect(bak)
    src.backup(dst)
    dst.close()
    s = sqlite3.connect(DB)
    b0 = sqlite3.connect(bak)
    tabs = [r[0] for r in s.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    d = 0
    for t in tabs:
        a = s.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
        cc = b0.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
        if a != cc:
            print("  TABLE DIFF", t, a, cc)
            d += 1
    print("BACKUP:", bak, os.path.getsize(bak), "B, table diffs=", d,
          "integrity=", b0.execute("PRAGMA integrity_check").fetchone()[0])
    s.close(); b0.close()

b = sqlite3.connect(bak)
mem = sqlite3.connect(":memory:")
b.backup(mem)
b.close()
cur = mem.cursor()
cur.execute("PRAGMA foreign_keys=OFF")
cur.execute("BEGIN IMMEDIATE")

# 断言 1：节点为空、全局编号无冲突、无全角括号、无悬空 weight_category_id
for r in ROWS:
    if cur.execute("SELECT 1 FROM product WHERE product_code=?", (r[1],)).fetchone():
        print("FAIL code exists", r[1]); sys.exit(2)
    if cur.execute("SELECT 1 FROM product WHERE product_name=? AND specification=?",
                   (r[2], r[3])).fetchone():
        print("FAIL namespec exists", r[1]); sys.exit(2)
    if any("（" in x or "）" in x for x in (r[2], r[3], r[4])):
        print("FAIL FW bracket", r[1]); sys.exit(2)
if cur.execute("SELECT COUNT(*) FROM product WHERE weight_category_id IS NOT NULL").fetchone()[0] != 0:
    print("FAIL weight_category_id non-null"); sys.exit(2)
before_node = cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0]
if before_node != 0:
    print("FAIL node before != 0:", before_node); sys.exit(2)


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
            return nm.get((norm(name), spec)) or nm.get((norm(name), "")) or ""
        return ""

    out = {}
    for tbl in ("shipping_records", "inbound_records", "loading_order_records"):
        out[tbl] = sum(1 for nm2, sp in conn.execute(
            "SELECT product_name, specification FROM %s" % tbl) if match(nm2, sp))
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
