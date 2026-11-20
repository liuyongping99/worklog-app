# -*- coding: utf-8 -*-
"""写入：下游三页 product_name/specification 全角括号→半角，显式 id 清单 + rowcount 断言。"""
import json
import sqlite3
import sys

DB = r"D:\WORKLOG-APP\worklog.db"
BAK = r"D:\BAK\worklog_20261118_162950.db"
FO, FC = "\uff08", "\uff09"
RECS = ("shipping_records", "inbound_records", "loading_order_records")
COLS = ("product_name", "specification")
SNAP = r"D:\WORKLOG-APP\tools\_snapshot_downstream_20261118.json"


def fail(msg):
    print("FAIL:", msg)
    sys.exit(2)


b = sqlite3.connect("file:" + BAK + "?mode=ro", uri=True)
b.row_factory = sqlite3.Row
snap = {}
for t in RECS:
    rows = b.execute(
        "SELECT id, product_name, specification FROM %s WHERE "
        "product_name LIKE ? OR product_name LIKE ? OR specification LIKE ? OR specification LIKE ?" % t,
        ("%" + FO + "%", "%" + FC + "%", "%" + FO + "%", "%" + FC + "%"),
    ).fetchall()
    snap[t] = {r["id"]: {c: r[c] for c in COLS} for r in rows}
b.close()
with open(SNAP, "w", encoding="utf-8") as f:
    json.dump(snap, f, ensure_ascii=False, indent=1)
print("SNAPSHOT:", SNAP, {t: len(v) for t, v in snap.items()})

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
cur = con.cursor()
cur.execute("PRAGMA foreign_keys=OFF")
cur.execute("BEGIN IMMEDIATE")
total_rc = 0
for t in RECS:
    ids = sorted(snap[t])
    if not ids:
        continue
    ph = ",".join("?" * len(ids))
    # 前置：id 集合仍在
    live = {r["id"] for r in cur.execute("SELECT id FROM %s WHERE id IN (%s)" % (t, ph), ids)}
    if live != set(ids):
        cur.execute("ROLLBACK")
        fail("%s live id set differs" % t)
    sets = ", ".join("%s=REPLACE(REPLACE(%s, ?, '('), ?, ')')" % (c, c) for c in COLS)
    args = [v for c in COLS for v in (FO, FC)] + ids
    rc = cur.execute("UPDATE %s SET %s WHERE id IN (%s)" % (t, sets, ph), args).rowcount
    if rc != len(ids):
        cur.execute("ROLLBACK")
        fail("%s rowcount=%d expected=%d" % (t, rc, len(ids)))
    # 逐字段断言
    for r in cur.execute("SELECT id, product_name, specification FROM %s WHERE id IN (%s)" % (t, ph), ids):
        old = snap[t][r["id"]]
        for c in COLS:
            ov, nv = old[c], r[c]
            if ov.replace(FO, "(").replace(FC, ")") != nv:
                cur.execute("ROLLBACK")
                fail("%s id=%s %s unexpected old=%r new=%r" % (t, r["id"], c, ov, nv))
            if (ov or "").count(" ") != (nv or "").count(" ") or (ov or "").count("\u3000") != (nv or "").count("\u3000"):
                cur.execute("ROLLBACK")
                fail("%s id=%s %s space changed" % (t, r["id"], c))
    total_rc += rc
    print("  %-22s updated=%d" % (t, rc))

cur.execute("COMMIT")
con.close()
print("COMMITTED total rows:", total_rc)
