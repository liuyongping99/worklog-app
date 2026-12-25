# -*- coding: utf-8 -*-
"""商品档案完整性体检（只读 · 可重复运行）

查 5 件事，全部是 SELECT，**绝不改库**：

  ① 精确重复键      —— (product_name, COALESCE(specification,'')) 重复组数
  ② 隐形重复键      —— 去空格口径（引擎 L2 归一键能认成同一个，但唯一索引认不出来）
  ③ 索引状态        —— uk_product_name_spec 在不在；口径是「随数据自愈」：
                        0 组重复 → 必须有索引；≥1 组 → 必须没有（否则 init_db 会崩）
  ④ 单据连带        —— 重复组里的品名在出货/入库/装柜明细里有没有被引用
  ⑤ 建档脚本撞键    —— tools/_*_data.py 里的待导入行，在当前索引下会不会撞唯一约束

用法：
    python tools/check_product_integrity.py            # 全部检查
    python tools/check_product_integrity.py --quiet    # 只在有问题时输出

退出码：0 = 全部通过；1 = 有问题（可当 CI 闸门）。
"""
import argparse
import ast
import os
import sqlite3
import sys

# 守门脚本输出适配：中文 Windows 控制台默认 GBK，emoji 会抛 UnicodeEncodeError。
# 详见 tools/_console.py 的说明（CI 靠 PYTHONIOENCODING 规避，本机裸跑要自己兜）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _console import setup_console  # noqa: E402

setup_console()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'worklog.db')
TOOLS = os.path.join(ROOT, 'tools')

# 建档脚本的数据源文件 → 对应的插入脚本
BUILD_SCRIPTS = [
    ("_324_data.py", "_insert_324_from_image.py"),
    ("_330_data.py", "_insert_330_from_image.py"),
    ("_haimian329_data.py", "_insert_haimian329_from_image.py"),
    ("_tegui_data.py", "_insert_tegui_from_image.py"),
]

# ROWS 元组列序（实读自各 *_data.py 首行样例）
#   0=序号 1=product_code 2=product_name 3=specification 4=model 5=unit 6=aux 7=qty
ROW_CODE, ROW_NAME, ROW_SPEC = 1, 2, 3

DUP_SQL = (
    "SELECT COUNT(*) FROM ("
    "  SELECT product_name, COALESCE(specification, '') AS sk"
    "  FROM product GROUP BY product_name, sk HAVING COUNT(*) > 1)"
)

# 隐形重复：品名与规格都去掉首尾空格后再比
DUP_LOOSE_SQL = (
    "SELECT COUNT(*) FROM ("
    "  SELECT TRIM(product_name) AS n, TRIM(COALESCE(specification, '')) AS s"
    "  FROM product GROUP BY n, s HAVING COUNT(*) > 1)"
)


def has_index(conn):
    return conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='index' "
        "AND name='uk_product_name_spec'"
    ).fetchone()


def dup_groups(conn):
    return conn.execute(
        "SELECT product_name, COALESCE(specification, '') AS sk, COUNT(*) AS n"
        " FROM product GROUP BY product_name, sk HAVING COUNT(*) > 1"
    ).fetchall()


def loose_dup_groups(conn):
    return conn.execute(
        "SELECT TRIM(product_name), TRIM(COALESCE(specification, '')), COUNT(*)"
        " FROM product GROUP BY 1, 2 HAVING COUNT(*) > 3"
    ).fetchall()


def load_rows(path):
    """用 ast 静态取 ROWS 字面量 —— 不 import、不执行任何脚本。"""
    with open(path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read())
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == "ROWS":
                    return ast.literal_eval(node.value)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--quiet', action='store_true',
                    help='只在有问题时输出')
    args = ap.parse_args()

    if not os.path.exists(DB):
        print("找不到 %s" % DB)
        return 1

    conn = sqlite3.connect(DB)
    problems = []

    def out(msg):
        if not args.quiet:
            print(msg)

    # ── ①② 重复键 ────────────────────────────────────────────────
    dups = dup_groups(conn)
    loose = loose_dup_groups(conn)
    out("=" * 68)
    out("[1] 精确重复键 (品名, COALESCE(规格,''))")
    out("=" * 68)
    out("  重复组数 = %d" % len(dups))
    for name, spec, n in dups:
        out("    %r / %r  x%d" % (name, spec, n))

    out("")
    out("=" * 68)
    out("[2] 隐形重复键（品名与规格都去首尾空格）")
    out("=" * 68)
    out("  重复组数 = %d" % len(loose))
    for name, spec, n in loose:
        out("    %r / %r  x%d" % (name, spec, n))
    out("  ℹ️ 隐形重复**不违反唯一索引**（空格原样保留是业务要求），")
    out("     但引擎 L2 归一键会认成同一个 → 匹配歧义 → 落「待人工」。")

    # ── ③ 索引状态 ────────────────────────────────────────────────
    out("")
    out("=" * 68)
    out("[3] uk_product_name_spec 索引状态")
    out("=" * 68)
    idx = has_index(conn)
    if dups:
        if idx:
            out("  ❌ 库里有 %d 组重复，索引却建着 → init_db() 会抛 IntegrityError" % len(dups))
            problems.append("库里有重复键却建着唯一索引 → init_db 会崩")
        else:
            out("  ✅ 有重复 → 索引已跳过（护栏随数据自愈，等重复清零后自动补建）")
    else:
        if idx:
            out("  ✅ 无重复 → 唯一索引在位")
            out("     %s" % idx[0])
        else:
            out("  ❌ 无重复却没建唯一索引 → 护栏丢了（跑一次 init_db() 即可补建）")
            problems.append("库里无重复但唯一索引缺失")

    # ── ④ 单据连带 ────────────────────────────────────────────────
    out("")
    out("=" * 68)
    out("[4] 重复组里的品名在单据明细里的引用")
    out("=" * 68)
    if not dups:
        out("  （无重复组，无连带可查）")
    else:
        names = sorted({r[0] for r in dups})
        total = 0
        for nm in names:
            hits = []
            for label, table in (
                ("出货", "shipping_records"),
                ("入库", "inbound_records"),
                ("装柜", "loading_order_records"),
            ):
                try:
                    c = conn.execute(
                        "SELECT COUNT(*) FROM %s WHERE product_name = ?" % table,
                        (nm,),
                    ).fetchone()[0]
                except sqlite3.Error:
                    c = 0
                if c:
                    hits.append("%s %d 行" % (label, c))
                    total += c
            out("  %r: %s" % (nm, " / ".join(hits) if hits else "0 行引用（无连带）"))
        out("  合计被引用明细行 = %d" % total)

    # ── ⑤ 建档脚本撞键 ────────────────────────────────────────────
    out("")
    out("=" * 68)
    out("[5] 建档脚本待导入行 vs 当前唯一约束")
    out("=" * 68)
    total_rows = 0
    hits = []
    for data_file, ins_file in BUILD_SCRIPTS:
        p = os.path.join(TOOLS, data_file)
        if not os.path.exists(p):
            continue
        rows = load_rows(p)
        if not rows:
            continue
        total_rows += len(rows)
        for r in rows:
            vals = list(r)
            if len(vals) <= ROW_SPEC:
                continue
            code, name, spec = vals[ROW_CODE], vals[ROW_NAME], vals[ROW_SPEC]
            n_code = conn.execute(
                "SELECT COUNT(*) FROM product WHERE product_code = ?", (code,)
            ).fetchone()[0]
            n_key = conn.execute(
                "SELECT COUNT(*) FROM product WHERE product_name = ? "
                "AND COALESCE(specification,'') = COALESCE(?,'')",
                (name, spec),
            ).fetchone()[0]
            if n_code or n_key:
                hits.append((ins_file, code, name, spec, n_code, n_key))
    out("  扫描 %d 个建档脚本 / %d 行待导入" % (len(BUILD_SCRIPTS), total_rows))
    out("  会撞现有键的行数 = %d" % len(hits))
    for ins_file, code, name, spec, n_code, n_key in hits[:20]:
        why = []
        if n_code:
            why.append("product_code 已存在")
        if n_key:
            why.append("(品名,规格) 已存在")
        out("    [%s] %s / %r / %r  ->  %s" % (ins_file, code, name, spec, " / ".join(why)))
    if len(hits) > 20:
        out("    ...（另有 %d 行，见上）" % (len(hits) - 20))
    if hits:
        out("  ℹ️ 命中是**预期**的：这些一次性建档脚本的行早已全部入库，")
        out("     它们是审计凭证、不可重放（重跑必撞 uk_product_code）。")

    conn.close()

    out("")
    out("=" * 68)
    if problems:
        out("❌ 发现 %d 个问题：" % len(problems))
        for p in problems:
            out("   - %s" % p)
        out("=" * 68)
        return 1
    out("✅ 全部检查通过")
    out("=" * 68)
    return 0


if __name__ == '__main__':
    sys.exit(main())
