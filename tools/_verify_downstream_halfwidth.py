# -*- coding: utf-8 -*-
"""独立复核：下游半角化逐字段读回 + 命中率 + 全库 diff + 探活。"""
import json
import sqlite3
import urllib.request

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = r"D:\BAK\worklog_20261118_162950.db"
SNAP = r"D:\WORKLOG-APP\tools\_snapshot_downstream_20261118.json"
FO, FC = "\uff08", "\uff09"
RECS = ("shipping_records", "inbound_records", "loading_order_records")
COLS = ("product_name", "specification")

with open(SNAP, encoding="utf-8") as f:
    snap = json.load(f)

live = sqlite3.connect("file:" + DB + "?mode=ro", uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)

print("=" * 72)
print("1. 逐字段读回")
print("=" * 72)
bad = space_err = 0
for t in RECS:
    for pid, old in snap[t].items():
        r = live.execute("SELECT product_name, specification FROM %s WHERE id=?" % t, (int(pid),)).fetchone()
        for c in COLS:
            ov, nv = old[c], r[c]
            if ov.replace(FO, "(").replace(FC, ")") != nv:
                bad += 1
                print("  BAD %s id=%s %s %r->%r" % (t, pid, c, ov, nv))
            if (ov or "").count(" ") != (nv or "").count(" ") or (ov or "").count("\u3000") != (nv or "").count("\u3000"):
                space_err += 1
print("UNEXPECTED_DIFF:", bad, "SPACE_ERR:", space_err)

print("=" * 72)
print("2. 全角残留（三页两列）")
print("=" * 72)
for t in RECS:
    for c in COLS:
        n = live.execute("SELECT COUNT(*) FROM %s WHERE %s LIKE ? OR %s LIKE ?" % (t, c, c),
                         ("%" + FO + "%", "%" + FC + "%")).fetchone()[0]
        print("  %-22s.%-16s FW=%d" % (t, c, n))

print("=" * 72)
print("3. 命中率（演练预期 2871/857/76）")
print("=" * 72)


def norm(name):
    return (name or "").replace(" ", "").replace("\u3000", "")


e, n = {}, {}
for r in live.execute("SELECT product_code, product_name, specification FROM product ORDER BY product_id"):
    code = r["product_code"] or ""
    if not code:
        continue
    name, spec = r["product_name"] or "", r["specification"] or ""
    e.setdefault((name, spec), code)
    n.setdefault((norm(name), spec), code)


def match(name, spec):
    if not name:
        return ""
    spec = (spec or "").strip()
    code = e.get((name, spec))
    if code:
        return code
    if spec:
        code = e.get((name, ""))
        if code:
            return code
        code = n.get((norm(name), spec))
        if code:
            return code
        code = n.get((norm(name), ""))
        if code:
            return code
    return ""


final_hits = {}
for t in RECS:
    rows = live.execute("SELECT product_name, specification FROM %s" % t).fetchall()
    hit = sum(1 for r in rows if match(r["product_name"], r["specification"]))
    final_hits[t] = hit
    print("  %-22s %d/%d" % (t, hit, len(rows)))

print("=" * 72)
print("4. 全库 diff + 完整性")
print("=" * 72)
tables = [r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
diffs = []
for t in tables:
    a = live.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
    b = bak.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
    if a != b:
        diffs.append((t, b, a))
print("  TABLE COUNT DIFFS:", diffs)
print("  product total:", live.execute("SELECT COUNT(*) FROM product").fetchone()[0])
print("  unique codes:", live.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("  integrity:", live.execute("PRAGMA integrity_check").fetchone()[0])
print("  FK violations:", live.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])

print("=" * 72)
print("5. 探活")
print("=" * 72)
for path in ("/products", "/shipping-records", "/inbound-records", "/loading-orders"):
    try:
        with urllib.request.urlopen("http://127.0.0.1:5050" + path, timeout=30) as resp:
            print("  ", path, resp.status)
    except Exception as ex:
        print("  ", path, "ERR", ex)

live.close()
bak.close()
