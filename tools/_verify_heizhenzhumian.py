# -*- coding: utf-8 -*-
"""独立进程复核：黑色珍珠棉 17 行逐字段 + 全库 diff + 命中 + 探活。"""
import sqlite3
import sys
import urllib.request
sys.path.insert(0, r"D:\WORKLOG-APP")
from tools._data_heizhenzhumian import ROWS

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = r"D:\BAK\worklog_20261118_190906.db"
CAT = 176

live = sqlite3.connect("file:" + DB + "?mode=ro", uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)

print("=" * 76)
print("1. 逐字段读回 17 行")
print("=" * 76)
fields = ("product_code", "product_name", "specification", "model", "base_unit", "aux_unit",
          "stock_quantity", "aux_quantity", "status", "category_id")
err = 0
for r in ROWS:
    line, code, name, spec, model, bu, au, stock, auxq = r
    row = live.execute("SELECT * FROM product WHERE product_code=?", (code,)).fetchone()
    if not row:
        print("  MISSING", code); err += 1; continue
    exp = (code, name, spec, model, bu, au, stock, auxq, 1, CAT)
    got = tuple(row[f] for f in fields)
    if got != exp:
        print("  MISMATCH", code)
        for f, e, g in zip(fields, exp, got):
            if e != g:
                print("    %s exp=%r got=%r" % (f, e, g))
        err += 1
print("  FIELD ERRORS:", err)

print("=" * 76)
print("2. 节点 / 完整性")
print("=" * 76)
print("  node count:", live.execute("SELECT COUNT(*) FROM product WHERE category_id=?", (CAT,)).fetchone()[0])
print("  product total:", live.execute("SELECT COUNT(*) FROM product").fetchone()[0])
print("  unique codes:", live.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("  FW in new rows:", live.execute(
    "SELECT COUNT(*) FROM product WHERE category_id=? AND (specification LIKE ? OR specification LIKE ? "
    "OR model LIKE ? OR model LIKE ? OR product_name LIKE ? OR product_name LIKE ?)",
    (CAT, "%（%", "%）%", "%（%", "%）%", "%（%", "%）%")).fetchone()[0])
print("  integrity:", live.execute("PRAGMA integrity_check").fetchone()[0])
print("  FK violations:", live.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])

print("=" * 76)
print("3. 全库 diff（改后 vs 备份）")
print("=" * 76)
cols = [r[1] for r in live.execute("PRAGMA table_info(product)")]
set_cols = [c for c in cols if c not in ("created_at", "updated_at")]
bk = {r[0]: tuple(r) for r in bak.execute("SELECT %s FROM product" % ",".join(set_cols))}
lv = {r[0]: tuple(r) for r in live.execute("SELECT %s FROM product" % ",".join(set_cols))}
added = sorted(set(lv) - set(bk))
removed = sorted(set(bk) - set(lv))
changed = [k for k in set(bk) & set(lv) if bk[k] != lv[k]]
print("  ADDED:", len(added), added)
print("  REMOVED:", len(removed), removed)
print("  CHANGED:", len(changed), changed[:20])
tables = [r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
nd = []
for t in tables:
    if t == "product":
        continue
    a = live.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
    b = bak.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
    if a != b:
        nd.append((t, b, a))
print("  NON-PRODUCT row diffs:", nd)

print("=" * 76)
print("4. 下游三页命中（新规格历史行数应为 0，命中不变）")
print("=" * 76)


def norm(n):
    return (n or "").replace(" ", "").replace("\u3000", "")


e, nm = {}, {}
for r in live.execute("SELECT product_code, product_name, specification FROM product ORDER BY product_id"):
    code = r["product_code"] or ""
    if not code:
        continue
    n, s = r["product_name"] or "", r["specification"] or ""
    e.setdefault((n, s), code); nm.setdefault((norm(n), s), code)


def match(n, s):
    if not n:
        return ""
    s = (s or "").strip()
    c = e.get((n, s))
    if c:
        return c
    if s:
        c = e.get((n, ""))
        if c:
            return c
        c = nm.get((norm(n), s))
        if c:
            return c
        c = nm.get((norm(n), ""))
        if c:
            return c
    return ""


batch = [(r[2], r[3]) for r in ROWS]
for t in ("shipping_records", "inbound_records", "loading_order_records"):
    rows = live.execute("SELECT product_name, specification FROM %s" % t).fetchall()
    hit = sum(1 for r in rows if match(r["product_name"], r["specification"]))
    bh = sum(1 for r in rows if (r["product_name"], r["specification"]) in batch)
    print("  %-22s hit=%-5d/%-5d | 本批规格历史行=%d" % (t, hit, len(rows), bh))

print("=" * 76)
print("5. 探活")
print("=" * 76)
for p in ("/products", "/shipping-records", "/inbound-records", "/loading-orders"):
    try:
        with urllib.request.urlopen("http://127.0.0.1:5050" + p, timeout=30) as resp:
            print("  ", p, resp.status)
    except Exception as ex:
        print("  ", p, "ERR", ex)

live.close(); bak.close()
