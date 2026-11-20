# -*- coding: utf-8 -*-
"""B白：WAL 在线备份 + 内存副本演练（增量：跳过 11 条重复，只插 1 条）。"""
import sqlite3
import os
import sys
from datetime import datetime
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_bbai import EXISTING, NEW

DB = r"D:\WORKLOG-APP\worklog.db"
CAT = 116

stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
bak = os.environ.get("BBAI_BACKUP") or r"D:\BAK\worklog_%s.db" % stamp
if os.environ.get("BBAI_BACKUP"):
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

# 断言 1：截图中 11 条重复项，按 (编号) 与 (品名,规格) 双口径都已存在于本节点
for line, code, name, spec in EXISTING:
    row = cur.execute(
        "SELECT product_name,specification FROM product WHERE product_code=? AND category_id=?",
        (code, CAT)).fetchone()
    if not row or row[0] != name or row[1] != spec:
        print("FAIL dup code not identical:", line, code, row); sys.exit(2)
print("DUP CHECK: 11/11 编号+品名+规格 完全一致 → SKIP")

# 断言 2：新增行编号/名规全局不存在
for r in NEW:
    line, code, name, spec = r[0], r[1], r[2], r[3]
    if cur.execute("SELECT 1 FROM product WHERE product_code=?", (code,)).fetchone():
        print("FAIL new code exists", code); sys.exit(2)
    if cur.execute("SELECT 1 FROM product WHERE product_name=? AND specification=?",
                   (name, spec)).fetchone():
        print("FAIL new namespec exists", code); sys.exit(2)
    if "（" in spec or "）" in spec or "（" in r[4] or "）" in r[4]:
        print("FAIL FW bracket", code); sys.exit(2)
if cur.execute("SELECT COUNT(*) FROM product WHERE weight_category_id IS NOT NULL").fetchone()[0] != 0:
    print("FAIL weight_category_id non-null"); sys.exit(2)
before_node = cur.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0]
if before_node != 11:
    print("FAIL node before != 11:", before_node); sys.exit(2)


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
for i, r in enumerate(NEW):
    # r[5]=基本单位 -> base_unit; r[6]=辅助单位可见文本 -> aux_unit
    cur.execute(SQL, (start + i, r[1], r[2], CAT, r[3], r[4], r[5], r[6],
                      None, r[7], r[8], None, None, None, 1))
after = hit(mem)
print("DRILL ids=", start, "..", start + len(NEW) - 1)
print("HIT before=", base)
print("HIT after =", after)
print("HIT delta =", {k: after[k] - base[k] for k in base})
print("node count=", mem.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0])
print("total=", mem.execute("SELECT COUNT(*) FROM product").fetchone()[0],
      "codes=", mem.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("integrity=", mem.execute("PRAGMA integrity_check").fetchone()[0])
print("DRILL OK")
