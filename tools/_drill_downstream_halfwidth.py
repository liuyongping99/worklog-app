# -*- coding: utf-8 -*-
"""演练：下游三页 product_name/specification 两列全角→半角，验证命中恢复。"""
import sqlite3

BAK = r"D:\BAK\worklog_20261118_162950.db"
FO, FC = "\uff08", "\uff09"
RECS = ("shipping_records", "inbound_records", "loading_order_records")
COLS = ("product_name", "specification")

src = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)
mem = sqlite3.connect(":memory:")
src.backup(mem)
src.close()
mem.row_factory = sqlite3.Row


def norm(name):
    return (name or "").replace(" ", "").replace("\u3000", "")


def lookup(conn):
    e, n = {}, {}
    for r in conn.execute("SELECT product_code, product_name, specification FROM product ORDER BY product_id"):
        code = r["product_code"] or ""
        if not code:
            continue
        name, spec = r["product_name"] or "", r["specification"] or ""
        e.setdefault((name, spec), code)
        n.setdefault((norm(name), spec), code)
    return e, n


def match(name, spec, e, n):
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


e, n = lookup(mem)


def stats():
    out = {}
    for t in RECS:
        rows = mem.execute("SELECT id, product_name, specification FROM %s" % t).fetchall()
        out[t] = (len(rows), sum(1 for r in rows if match(r["product_name"], r["specification"], e, n)))
    return out


base = stats()
print("BASELINE:", base)

# 改前快照（下游受影响行）
before = {}
for t in RECS:
    rows = mem.execute(
        "SELECT id, product_name, specification FROM %s WHERE "
        "product_name LIKE ? OR product_name LIKE ? OR specification LIKE ? OR specification LIKE ?" % t,
        ("%" + FO + "%", "%" + FC + "%", "%" + FO + "%", "%" + FC + "%"),
    ).fetchall()
    before[t] = {r["id"]: (r["product_name"], r["specification"]) for r in rows}
    print("  %-22s affected rows=%d" % (t, len(rows)))

# 演练写入
mem.execute("PRAGMA foreign_keys=OFF")
mem.execute("BEGIN IMMEDIATE")
changed = {}
for t in RECS:
    ids = list(before[t].keys())
    rc = 0
    if ids:
        ph = ",".join("?" * len(ids))
        sets = ", ".join("%s=REPLACE(REPLACE(%s, ?, '('), ?, ')')" % (c, c) for c in COLS)
        args = [v for c in COLS for v in (FO, FC)] + ids
        rc = mem.execute("UPDATE %s SET %s WHERE id IN (%s)" % (t, sets, ph), args).rowcount
    changed[t] = rc
mem.execute("COMMIT")
print("AFFECTED:", changed)

after = stats()
print("AFTER  :", after)
print("DELTA  :", {t: after[t][1] - base[t][1] for t in RECS})

# 逐字段核对 + 空格
bad = space_err = fw_left = 0
for t in RECS:
    for pid, (on, os_) in before[t].items():
        row = mem.execute("SELECT product_name, specification FROM %s WHERE id=?" % t, (pid,)).fetchone()
        for old, new in ((on, row["product_name"]), (os_, row["specification"])):
            if old.replace(FO, "(").replace(FC, ")") != new:
                bad += 1
            if (old or "").count(" ") != (new or "").count(" ") or (old or "").count("\u3000") != (new or "").count("\u3000"):
                space_err += 1
            if new and (FO in new or FC in new):
                fw_left += 1
print("UNEXPECTED_DIFF:", bad, "SPACE_ERR:", space_err, "FW_LEFT:", fw_left)
print("integrity:", mem.execute("PRAGMA integrity_check").fetchone()[0])
print("FK:", mem.execute("SELECT COUNT(*) FROM pragma_foreign_key_check").fetchone()[0])
mem.close()
