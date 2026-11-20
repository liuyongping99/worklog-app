# -*- coding: utf-8 -*-
"""内存演练：规格列全角括号→半角，对比下游三页匹配命中与完整性。"""
import sqlite3

BAK = r"D:\BAK\worklog_20261118_160024.db"
FW_OPEN, FW_CLOSE = "\uff08", "\uff09"

src = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)
src.row_factory = sqlite3.Row
mem = sqlite3.connect(":memory:")
src.backup(mem)
src.close()
mem.row_factory = sqlite3.Row

# 待改行显式清单
todo = [
    dict(r)
    for r in mem.execute(
        "SELECT product_id, product_code, product_name, specification, model, category_id "
        "FROM product WHERE specification LIKE ? OR specification LIKE ? ORDER BY product_id",
        ("%" + FW_OPEN + "%", "%" + FW_CLOSE + "%"),
    )
]
print("TODO rows:", len(todo), "ids:", [r["product_id"] for r in todo])


def norm(name):
    return (name or "").replace(" ", "").replace("\u3000", "")


def build_lookup(conn):
    exact, nm = {}, {}
    for r in conn.execute(
        "SELECT product_code, product_name, specification FROM product ORDER BY product_id"
    ):
        code = r["product_code"] or ""
        if not code:
            continue
        name, spec = r["product_name"] or "", r["specification"] or ""
        exact.setdefault((name, spec), code)
        nm.setdefault((norm(name), spec), code)
    return exact, nm


def match(name, spec, exact, nm):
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


RECS = (
    ("shipping_records", "shipping"),
    ("inbound_records", "inbound"),
    ("loading_order_records", "loading"),
)


def hit_stats(exact, nm):
    out = {}
    for tbl, label in RECS:
        rows = mem.execute(
            "SELECT id, product_name, specification FROM %s" % tbl
        ).fetchall()
        total = len(rows)
        hit = sum(1 for r in rows if match(r["product_name"], r["specification"], exact, nm))
        fw_rows = [
            r
            for r in rows
            if r["specification"] and (FW_OPEN in r["specification"] or FW_CLOSE in r["specification"])
        ]
        fw_hit_before = sum(
            1 for r in fw_rows if match(r["product_name"], r["specification"], exact, nm)
        )
        out[label] = (total, hit, len(fw_rows), fw_hit_before)
    return out


before_exact, before_nm = build_lookup(mem)
before = hit_stats(before_exact, before_nm)
print("=" * 72)
print("BEFORE  (total_rows, matched, fw_spec_rows, fw_spec_matched)")
for k, v in before.items():
    print("  %-10s %s" % (k, v))

# 演练 UPDATE：只动 specification，空格原样保留
mem.execute("PRAGMA foreign_keys=OFF")
mem.execute("BEGIN IMMEDIATE")
ids = [r["product_id"] for r in todo]
ph = ",".join("?" * len(ids))
mem.execute(
    "UPDATE product SET specification = "
    "REPLACE(REPLACE(specification, ?, '('), ?, ')') "
    "WHERE product_id IN (%s)" % ph,
    [FW_OPEN, FW_CLOSE] + ids,
)
mem.execute("COMMIT")

after_exact, after_nm = build_lookup(mem)
after = hit_stats(after_exact, after_nm)
print("=" * 72)
print("AFTER   (total_rows, matched, fw_spec_rows, fw_spec_matched)")
for k, v in after.items():
    print("  %-10s %s" % (k, v))
print("=" * 72)
print("DELTA (matched_after - matched_before):")
for k in before:
    print("  %-10s %+d" % (k, after[k][1] - before[k][1]))

# 完整性
print("=" * 72)
print("spec still has FW:", mem.execute(
    "SELECT COUNT(*) FROM product WHERE specification LIKE ? OR specification LIKE ?",
    ("%" + FW_OPEN + "%", "%" + FW_CLOSE + "%"),
).fetchone()[0])
print("product total:", mem.execute("SELECT COUNT(*) FROM product").fetchone()[0])
print("unique codes:", mem.execute("SELECT COUNT(DISTINCT product_code) FROM product").fetchone()[0])
print("integrity:", mem.execute("PRAGMA integrity_check").fetchone()[0])
print("FK violations:", mem.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])

# 空格数量前后对比（确认空格未被改动）
print("=" * 72)
print("SPACE check on 46 rows:")
src2 = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)
space_diff = 0
for r in todo:
    new = mem.execute(
        "SELECT specification FROM product WHERE product_id=?", (r["product_id"],)
    ).fetchone()[0]
    if new.count(" ") != r["specification"].count(" ") or new.count("\u3000") != r["specification"].count("\u3000"):
        space_diff += 1
        print("  SPACE CHANGED id=%s old=%r new=%r" % (r["product_id"], r["specification"], new))
print("space_changed_rows:", space_diff)
src2.close()
mem.close()
