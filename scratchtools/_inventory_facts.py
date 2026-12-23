# -*- coding: utf-8 -*-
"""一次性事实盘点（2026-12-23）：为 CLAUDE.md 全面刷新产出权威数字。

口径说明（与仓库既有约定一致）：
  - 行数 = 文件总行数（含空行），等价于 `wc -l` / len(splitlines())
  - 端点   = 蓝图装饰器统计（AST）+ url_map 口径（一次性空库，不碰生产库）
  - 表/索引 = 只读连生产库 sqlite_master 统计
输出：控制台打印 markdown 片段，供人工/脚本贴进 CLAUDE.md。
"""
import ast
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(r"D:\worklog-app")


def nlines(p: Path) -> int:
    return len(p.read_text(encoding="utf-8", errors="replace").splitlines())


def py_files(d: Path):
    return sorted(p for p in d.rglob("*.py") if "__pycache__" not in p.parts)


def show(title, rows):
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)
    for r in rows:
        print(r)


# ── 1. blueprints ────────────────────────────────────────────────────────
bpdir = ROOT / "blueprints"
rows = []
for p in py_files(bpdir):
    rel = p.relative_to(bpdir).as_posix()
    tree = ast.parse(p.read_text(encoding="utf-8"))
    nroutes = 0
    insts = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if isinstance(dec, ast.Call):
                    fn = dec.func
                    name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                    if name == "route":
                        nroutes += 1
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id.endswith("Blueprint"):
                    insts.append(t.id)
    rows.append((nlines(p), rel, nroutes, ",".join(insts)))
rows.sort(reverse=True)
show("BLUEPRINTS (行数 / 路由数 / Blueprint 实例)", [f"{n:6d}  {r:42s} routes={rt:3d}  {inst}" for n, r, rt, inst in rows])
print(f"总 .py = {len(rows)}   总行数 = {sum(n for n, _, _, _ in rows)}")

# ── 2. models ───────────────────────────────────────────────────────────
mdir = ROOT / "models"
rows = []
for p in py_files(mdir):
    tree = ast.parse(p.read_text(encoding="utf-8"))
    cls = [n.name for n in tree.body if isinstance(n, ast.ClassDef)]
    rows.append((nlines(p), p.name, cls))
rows.sort(reverse=True)
show("MODELS", [f"{n:6d}  {f:26s} {len(c):3d} classes  {', '.join(c)}" for n, f, c in rows])
print(f"总 .py = {len(rows)}   总行数 = {sum(n for n, _, _ in rows)}   顶层类合计 = {sum(len(c) for _, _, c in rows)}")

# ── 3. templates ────────────────────────────────────────────────────────
tdir = ROOT / "templates"
main, mob = [], []
for p in sorted(tdir.rglob("*.html")):
    rel = p.relative_to(tdir).as_posix()
    (mob if rel.startswith("mobile/") else main).append((nlines(p), rel))
main.sort(reverse=True)
mob.sort(reverse=True)
show("TEMPLATES main", [f"{n:6d}  {r}" for n, r in main])
print(f"main {len(main)} 个 / {sum(n for n, _ in main)} 行")
show("TEMPLATES mobile", [f"{n:6d}  {r}" for n, r in mob])
print(f"mobile {len(mob)} 个 / {sum(n for n, _ in mob)} 行")
print(f"合计 {len(main)+len(mob)} 个 / {sum(n for n,_ in main)+sum(n for n,_ in mob)} 行")

# ── 4. static ───────────────────────────────────────────────────────────
for sub in ("js", "css"):
    d = ROOT / "static" / sub
    fs = sorted(((nlines(p), p.name) for p in d.iterdir() if p.is_file()), reverse=True)
    show(f"STATIC/{sub}", [f"{n:6d}  {f}" for n, f in fs])
    print(f"{sub} {len(fs)} 个 / {sum(n for n,_ in fs)} 行")
sv = ROOT / "static" / "vendor"
if sv.exists():
    for p in sorted(sv.iterdir()):
        print(f"static/vendor/{p.name}  {p.stat().st_size/1048576:.1f} MB")

# ── 5. tests ────────────────────────────────────────────────────────────
tdir = ROOT / "tests"
tpy = [p for p in tdir.rglob("*.py")]
tjs = [p for p in tdir.rglob("*.js")]
show("TESTS", [f"{p.relative_to(tdir).as_posix()}" for p in sorted(tpy)])
print(f"tests .py = {len(tpy)} / {sum(nlines(p) for p in tpy)} 行 ; .js = {len(tjs)}")
fixdir = tdir / "fixtures"
if fixdir.exists():
    print("fixtures:", sum(1 for _ in fixdir.rglob("*") if _.is_file()), "files")
mani = tdir / "ci_manifest.txt"
if mani.exists():
    print("ci_manifest 条目:", len(mani.read_text(encoding='utf-8').split()))

# ── 6. tools ────────────────────────────────────────────────────────────
tdir = ROOT / "tools"
top = [p for p in tdir.iterdir() if p.is_file()]
rec = [p for p in (tdir / "recovery").rglob("*") if p.is_file()] if (tdir / "recovery").exists() else []
show("TOOLS top-level", [f"{nlines(p):6d}  {p.name}" for p in sorted(top, key=nlines, reverse=True)])
print(f"tools 顶层 {len(top)} 个 / {sum(nlines(p) for p in top)} 行")
if rec:
    show("TOOLS/recovery", [f"{nlines(p):6d}  {p.relative_to(tdir).as_posix()}" for p in sorted(rec, key=nlines, reverse=True)])
    print(f"recovery {len(rec)} 个 / {sum(nlines(p) for p in rec)} 行")

# ── 7. docs ─────────────────────────────────────────────────────────────
ddir = ROOT / "docs"
for sub in sorted(p for p in ddir.iterdir() if p.is_dir()):
    fs = [p for p in sub.rglob("*") if p.is_file()]
    print(f"docs/{sub.name:12s} {len(fs):3d} 个文件 / {sum(nlines(p) for p in fs if p.suffix in ('.md','.MD'))} 行 (md)")
print("docs 顶层:", [p.name for p in ddir.iterdir() if p.is_file()])

# ── 8. sql / upload / root ──────────────────────────────────────────────
sqld = ROOT / "sql"
sf = [p for p in sqld.iterdir() if p.is_file()]
print(f"sql {len(sf)} 个: {sorted(p.name for p in sf)}")
up = ROOT / "upload"
print("upload 子目录:", sorted(p.name for p in up.iterdir() if p.is_dir()))
print("upload 文件数:", sum(1 for p in up.rglob("*") if p.is_file()))
for p in sorted(ROOT.glob("*.py")):
    print(f"root {p.name:26s} {nlines(p):6d} 行")

# ── 9. 数据库 ───────────────────────────────────────────────────────────
con = sqlite3.connect(ROOT / "worklog.db")
cur = con.cursor()
tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
explicit = cur.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchone()[0]
auto = cur.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND sql IS NULL").fetchone()[0]
views = cur.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0]
uv = cur.execute("PRAGMA user_version").fetchone()[0]
print(f"\nDB: 表 {len(tables)}（含 sqlite_sequence）→ 业务 {len([t for t in tables if not t.startswith('sqlite_')])}")
print(f"索引: 显式 {explicit} + autoindex {auto} = {explicit+auto} ; 视图 {views} ; user_version={uv}")
print("表:", tables)

# ── 10. 端点（url_map 口径，一次性空库）────────────────────────────────
sys.path.insert(0, str(ROOT))
scratch = ROOT / "_inv_scratch.db"
os.environ["WORKLOG_DB"] = str(scratch)
from app import create_app  # noqa: E402

app = create_app()
rules = list(app.url_map.iter_rules())
methods = sum(len(set(r.methods or ()) - {"HEAD", "OPTIONS"}) for r in rules)
print(f"\nURL_MAP: rule {len(rules)} ; 显式端点方法 {methods} ; Blueprint 实例 {len(app.blueprints)}")
print("Blueprint 实例:", sorted(app.blueprints.keys()))
try:
    scratch.unlink()
except OSError:
    pass
