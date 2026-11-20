# -*- coding: utf-8 -*-
"""独立进程复核：三列半角化逐字段读回 + 完整性 + 下游命中 + 探活。"""
import json
import sqlite3
import urllib.request

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = r"D:\BAK\worklog_20261118_160024.db"
SNAP = r"D:\WORKLOG-APP\tools\_snapshot_three_columns_20261118.json"
FO, FC = "\uff08", "\uff09"
COLS = ("product_name", "specification", "model")

with open(SNAP, encoding="utf-8") as f:
    snap = json.load(f)

live = sqlite3.connect("file:" + DB + "?mode=ro", uri=True)
live.row_factory = sqlite3.Row
bak = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)
bak.row_factory = sqlite3.Row

print("=" * 72)
print("1. 逐字段读回（对照写入前快照）")
print("=" * 72)
changed = {c: 0 for c in COLS}
space_err = 0
unexpected = 0
coldiff = []
for pid, old in snap.items():
    row = live.execute(
        "SELECT product_id, product_name, specification, model FROM product WHERE product_id=?",
        (int(pid),),
    ).fetchone()
    if not row:
        print("  ROW MISSING", pid)
        coldiff.append((pid, "ROW_MISSING", "", ""))
        continue
    for c in COLS:
        ov, nv = old[c], row[c]
        if ov == nv:
            continue
        changed[c] += 1
        if ov.replace(FO, "(").replace(FC, ")") != nv:
            unexpected += 1
            print("  UNEXPECTED id=%s %s old=%r new=%r" % (pid, c, ov, nv))
        if (ov or "").count(" ") != (nv or "").count(" ") or (ov or "").count("\u3000") != (nv or "").count("\u3000"):
            space_err += 1
print("FIELD_CHANGED:", changed)
print("UNEXPECTED_DIFF:", unexpected, "SPACE_ERR:", space_err)

print("=" * 72)
print("2. 全角残留 / 基线")
print("=" * 72)
fw = live.execute(
    "SELECT COUNT(*) FROM product WHERE "
    + " OR ".join("%s LIKE ? OR %s LIKE ?" % (c, c) for c in COLS),
    [v for c in COLS for v in ("%" + FO + "%", "%" + FC + "%")],
).fetchone()[0]
print("FW left in product 3 cols:", fw)
print("product total:", live.execute("SELECT COUNT(*) FROM product").fetchone()[0])
print("unique codes:", live.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("integrity:", live.execute("PRAGMA integrity_check").fetchone()[0])
print("FK violations:", live.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])

print("=" * 72)
print("3. 与备份全库 diff（改后 vs 改前）")
print("=" * 72)
added = removed = 0
changed_rows = 0
cols = [r[1] for r in live.execute("PRAGMA table_info(product)")]
set_cols = [c for c in cols if c not in ("created_at", "updated_at")]
bk = {r[0]: tuple(r) for r in bak.execute("SELECT %s FROM product" % ",".join(set_cols))}
lv = {r[0]: tuple(r) for r in live.execute("SELECT %s FROM product" % ",".join(set_cols))}
added = sorted(set(lv) - set(bk))
removed = sorted(set(bk) - set(lv))
for k in set(bk) & set(lv):
    if bk[k] != lv[k]:
        changed_rows += 1
        idx = [i for i, (a, bb) in enumerate(zip(bk[k], lv[k])) if a != bb]
        fields = [set_cols[i] for i in idx]
        if set(fields) - set(COLS):
            print("  OUT-OF-SCOPE CHANGE id=%s fields=%s" % (k, fields))
print("ADDED:", len(added), "REMOVED:", len(removed), "CHANGED:", changed_rows)
tables = [r[0] for r in live.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
non_product_diff = []
for t in tables:
    if t == "product":
        continue
    a = live.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
    bb = bak.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
    if a != bb:
        non_product_diff.append((t, bb, a))
print("NON-PRODUCT row count diffs:", non_product_diff)

print("=" * 72)
print("4. 下游三页匹配命中（对照演练预期 2860/853/74 → 2847/846/74）")
print("=" * 72)


def norm(name):
    return (name or "").replace(" ", "").replace("\u3000", "")


exact, nm = {}, {}
for r in live.execute("SELECT product_code, product_name, specification FROM product ORDER BY product_id"):
    code = r["product_code"] or ""
    if not code:
        continue
    name, spec = r["product_name"] or "", r["specification"] or ""
    exact.setdefault((name, spec), code)
    nm.setdefault((norm(name), spec), code)


def match(name, spec):
    if not name:
        return ""
    spec = (spec or "").strip()
    code = exact.get((name, spec))
    if code:
        return code
    if spec:
        code = exact.get((name, ""))
        if code:
            return code
        code = nm.get((norm(name), spec))
        if code:
            return code
        code = nm.get((norm(name), ""))
        if code:
            return code
    return ""


for t in ("shipping_records", "inbound_records", "loading_order_records"):
    rows = live.execute("SELECT product_name, specification FROM %s" % t).fetchall()
    hit = sum(1 for r in rows if match(r["product_name"], r["specification"]))
    print("  %-22s %d/%d" % (t, hit, len(rows)))

print("=" * 72)
print("5. 5050 探活")
print("=" * 72)
for path in ("/products", "/shipping-records", "/inbound-records"):
    try:
        with urllib.request.urlopen("http://127.0.0.1:5050" + path, timeout=5) as resp:
            print("  ", path, resp.status)
    except Exception as e:
        print("  ", path, "ERR", e)

live.close()
bak.close()
