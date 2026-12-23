# -*- coding: utf-8 -*-
"""生成 docs/guide/文件清单.md（CLAUDE.md「目录结构」「重要文件参考」的详述源）。

设计：
  · 行数 / 端点数 / 类数 / 文件数 —— **现算**（磁盘 + AST），不写死
  · 「这个文件干嘛的」—— 读 scratchtools/_file_descriptions.json（人维护，不自动生成）
  · 幂等：可反复跑，数字漂了直接重跑即可

用法：
    python scratchtools/_gen_file_inventory_md.py            # 演练，打印到控制台
    python scratchtools/_gen_file_inventory_md.py --write    # 落盘 docs/guide/文件清单.md
"""
import ast
import io
import json
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path

ROOT = Path(r"D:\worklog-app")
DOC = ROOT / "docs" / "guide" / "文件清单.md"
DESC = ROOT / "scratchtools" / "_file_descriptions.json"

STAMP = date.today().isoformat()
desc = json.loads(DESC.read_text(encoding="utf-8"))


def nlines(p: Path) -> int:
    return len(p.read_text(encoding="utf-8", errors="replace").splitlines())


def py_files(d: Path):
    return sorted(p for p in d.rglob("*.py") if "__pycache__" not in p.parts)


def route_count(p: Path) -> int:
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except SyntaxError:
        return 0
    n = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for d in node.decorator_list:
                if isinstance(d, ast.Call):
                    f = d.func
                    name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                    if name == "route":
                        n += 1
    return n


def class_count(p: Path) -> int:
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except SyntaxError:
        return 0
    return sum(1 for n in tree.body if isinstance(n, ast.ClassDef))


def blueprint_instances(p: Path):
    """数 `bp = Blueprint(...)` / `bp_api = Blueprint(...)` 这种实例。

    ⚠️ 别按变量名后缀判（`bp` / `bp_api` 都不以 Blueprint 结尾）——
    按**右值是不是 Blueprint(...) 调用**判。
    """
    try:
        tree = ast.parse(p.read_text(encoding="utf-8"))
    except SyntaxError:
        return []
    out = []
    for node in tree.body:
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
            continue
        f = node.value.func
        name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
        if name == "Blueprint" or name.endswith("Blueprint"):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out.append(t.id)
    return out


def d(sec, key, field="desc"):
    return desc.get(sec, {}).get(key, {}).get(field, "")


def fmt(n):
    return f"{n:,}"


out = []
w = out.append

# ══════════════════════════════════════════════════════════════════════
# 头部
# ══════════════════════════════════════════════════════════════════════
w("# 文件清单（逐文件行数 + 用途）")
w("")
w("> **定位**：`CLAUDE.md`「目录结构」「重要文件参考」两节的**详述源** —— CLAUDE.md 只留口径与索引，不重复逐文件行数。")
w("> **生成**：`python scratchtools/_gen_file_inventory_md.py --write`")
w(">   · 行数 / 端点数 / 类数 / 文件数 = **现算**（磁盘 + AST）")
w(">   · 「这个文件干嘛的」= 读 `scratchtools/_file_descriptions.json`（人维护的那部分）")
w("> **口径**：行数 = **文件总行数（含空行）**，等价于 `wc -l`。")
w(">   ⚠️ PowerShell 的 `Get-Content | Measure-Object -Line` **不数空行**，与本口径差几行，别混用。")
w(f"> **最近生成**：{STAMP}")
w("")

# ══════════════════════════════════════════════════════════════════════
# 1. 汇总
# ══════════════════════════════════════════════════════════════════════
bpdir = ROOT / "blueprints"
bp_all = py_files(bpdir)
bp_bp = [p for p in bp_all if route_count(p) > 0]
bp_aux = [p for p in bp_all if route_count(p) == 0 and p.name != "__init__.py"
          and "ocr" not in p.relative_to(bpdir).parts]
bp_ocr = [p for p in bp_all if "ocr" in p.relative_to(bpdir).parts]
n_inst = sum(len(blueprint_instances(p)) for p in bp_bp)

mdir = ROOT / "models"
m_all = py_files(mdir)
m_classes = sum(class_count(p) for p in m_all)

tdir = ROOT / "templates"
t_main = sorted(p for p in tdir.glob("*.html"))
t_mob = sorted(p for p in (tdir / "mobile").glob("*.html"))

jsdir = ROOT / "static" / "js"
cssdir = ROOT / "static" / "css"
js_files = sorted(p for p in jsdir.iterdir() if p.is_file() and p.suffix == ".js")
css_files = sorted(p for p in cssdir.iterdir() if p.is_file() and p.suffix == ".css")

tdir_tests = ROOT / "tests"
t_py = [p for p in tdir_tests.rglob("*.py")]
t_js = [p for p in tdir_tests.rglob("*.js")]
mani = tdir_tests / "ci_manifest.txt"
mani_n = len(mani.read_text(encoding="utf-8").split()) if mani.exists() else 0

tools = ROOT / "tools"
tool_top = [p for p in tools.iterdir() if p.is_file()]
tool_rec = [p for p in (tools / "recovery").rglob("*")
            if p.is_file() and "__pycache__" not in p.parts] \
    if (tools / "recovery").exists() else []

w("## 1. 汇总")
w("")
w("| 域 | 文件数 | 行数 | 备注 |")
w("| --- | --- | --- | --- |")
w(f"| `app.py` + `logging_setup.py` | 2 | {fmt(nlines(ROOT / 'app.py') + nlines(ROOT / 'logging_setup.py'))} | 入口 + 日志初始化 |")
w(f"| `blueprints/` | {len(bp_all)} .py | {fmt(sum(nlines(p) for p in bp_all))} | {len(bp_bp)} 蓝图文件 → **{n_inst} 个 Blueprint 实例** + {len(bp_aux)} 辅助 + {len(bp_ocr)} 个 `ocr/` 子包 |")
w(f"| `models/` | {len(m_all)} .py | {fmt(sum(nlines(p) for p in m_all))} | **{m_classes} 个顶层类** |")
w(f"| `templates/` | {len(t_main) + len(t_mob)} | {fmt(sum(nlines(p) for p in t_main + t_mob))} | {len(t_main)} 主目录 + {len(t_mob)} `mobile/` |")
w(f"| `static/js/` | {len(js_files)} | {fmt(sum(nlines(p) for p in js_files))} | |")
w(f"| `static/css/` | {len(css_files)} | {fmt(sum(nlines(p) for p in css_files))} | |")
w(f"| `tests/` | {len(t_py)} .py | {fmt(sum(nlines(p) for p in t_py))} | + {len(t_js)} 个 jsdom 脚本；L2 清单 **{mani_n} 条** |")
w(f"| `tools/` | {len(tool_top)} 顶层 + {len(tool_rec)} `recovery/` | {fmt(sum(nlines(p) for p in tool_top + tool_rec))} | 主程序引用的工具 |")
w("")

# ══════════════════════════════════════════════════════════════════════
# 2. blueprints
# ══════════════════════════════════════════════════════════════════════
w(f"## 2. `blueprints/`（{len(bp_all)} 个 .py，{fmt(sum(nlines(p) for p in bp_all))} 行）")
w("")
w(f"### 2.1 蓝图文件（{len(bp_bp)} 个 → {n_inst} 个 Blueprint 实例）")
w("")
w("| 文件 | 行数 | 端点 | 关键内容 |")
w("| --- | --- | --- | --- |")
for p in sorted(bp_bp, key=lambda x: -nlines(x)):
    rel = "blueprints/" + p.name
    w(f"| `{p.name}` | {fmt(nlines(p))} | {route_count(p)} | {d('blueprints', rel)} |")
w("")
w(f"### 2.2 辅助模块（{len(bp_aux)} 个，无 route）")
w("")
w("| 文件 | 行数 | 关键内容 |")
w("| --- | --- | --- |")
for p in sorted(bp_aux, key=lambda x: -nlines(x)):
    rel = "blueprints/" + p.name
    w(f"| `{p.name}` | {fmt(nlines(p))} | {d('blueprints', rel)} |")
w("")
w(f"### 2.3 `ocr/` 子包（{len(bp_ocr)} 个）")
w("")
w("| 文件 | 行数 |")
w("| --- | --- |")
for p in sorted(bp_ocr, key=lambda x: -nlines(x)):
    w(f"| `{p.relative_to(bpdir).as_posix()}` | {fmt(nlines(p))} |")
w("")

# ══════════════════════════════════════════════════════════════════════
# 3. models
# ══════════════════════════════════════════════════════════════════════
w(f"## 3. `models/`（{len(m_all)} 个 .py，{fmt(sum(nlines(p) for p in m_all))} 行，{m_classes} 个顶层类）")
w("")
w("| 文件 | 行数 | 类数 | 关键类 |")
w("| --- | --- | --- | --- |")
for p in sorted(m_all, key=lambda x: -nlines(x)):
    rel = "models/" + p.name
    cls = class_count(p)
    w(f"| `{p.name}` | {fmt(nlines(p))} | {cls if cls else '—'} | {d('models', rel)} |")
w("")

# ══════════════════════════════════════════════════════════════════════
# 4. templates
# ══════════════════════════════════════════════════════════════════════
w(f"## 4. `templates/`（{len(t_main) + len(t_mob)} 个，{fmt(sum(nlines(p) for p in t_main + t_mob))} 行）")
w("")
w(f"### 4.1 主目录（{len(t_main)} 个）")
w("")
w("| 文件 | 行数 | 说明 |")
w("| --- | --- | --- |")
for p in sorted(t_main, key=lambda x: -nlines(x)):
    w(f"| `{p.name}` | {fmt(nlines(p))} | {d('templates', p.name)} |")
w("")
w(f"### 4.2 `mobile/`（{len(t_mob)} 个）")
w("")
w("| 文件 | 行数 |")
w("| --- | --- |")
for p in sorted(t_mob, key=lambda x: -nlines(x)):
    w(f"| `{p.name}` | {fmt(nlines(p))} |")
w("")

# ══════════════════════════════════════════════════════════════════════
# 5. static
# ══════════════════════════════════════════════════════════════════════
w("## 5. `static/`")
w("")
w(f"### 5.1 `js/`（{len(js_files)} 个，{fmt(sum(nlines(p) for p in js_files))} 行）")
w("")
w("| 文件 | 行数 |")
w("| --- | --- |")
for p in sorted(js_files, key=lambda x: -nlines(x)):
    w(f"| `{p.name}` | {fmt(nlines(p))} |")
w("")
w(f"### 5.2 `css/`（{len(css_files)} 个，{fmt(sum(nlines(p) for p in css_files))} 行）")
w("")
w("| 文件 | 行数 |")
w("| --- | --- |")
for p in sorted(css_files, key=lambda x: -nlines(x)):
    w(f"| `{p.name}` | {fmt(nlines(p))} |")
w("")
sv = ROOT / "static" / "vendor"
if sv.exists():
    w("### 5.3 `vendor/`")
    w("")
    for p in sorted(sv.iterdir()):
        if p.is_file():
            w(f"- `{p.name}` — {p.stat().st_size / 1048576:.1f} MB（第三方本地化，已入库）")
    w("")

# ══════════════════════════════════════════════════════════════════════
# 6. 端点 / 数据库口径
# ══════════════════════════════════════════════════════════════════════
w("## 6. 端点与数据库口径")
w("")
w("| 口径 | 数字 | 怎么算的 |")
w("| --- | --- | --- |")
try:
    sys.path.insert(0, str(ROOT))
    scratch = ROOT / "_geninv_scratch.db"
    os.environ["WORKLOG_DB"] = str(scratch)
    from app import create_app  # noqa: E402
    app = create_app()
    rules = list(app.url_map.iter_rules())
    methods = sum(len(set(r.methods or ()) - {"HEAD", "OPTIONS"}) for r in rules)
    w(f"| url_map rule | **{len(rules)}** | `create_app().url_map`，一次性空库 |")
    w(f"| 显式端点方法 | **{methods}** | 扣掉 Flask 自动补的 HEAD / OPTIONS |")
    w(f"| Blueprint 实例 | **{len(app.blueprints)}** | `app.blueprints` |")
    try:
        scratch.unlink()
    except OSError:
        pass
except Exception as e:                                     # noqa: BLE001
    w(f"| url_map | 盘点失败 | `{e}` |")
w(f"| 蓝图装饰器端点 | **{sum(route_count(p) for p in bp_all)}** | AST 统计 `@*.route`（与 url_map 口径**不可混用**） |")
w("")
try:
    con = sqlite3.connect(f"file:{ROOT / 'worklog.db'}?mode=ro", uri=True)
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    expl = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchone()[0]
    auto = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND sql IS NULL").fetchone()[0]
    views = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0]
    uv = con.execute("PRAGMA user_version").fetchone()[0]
    con.close()
    w(f"数据库（只读实测）：**{len(tables)} 张表** / **{expl + auto} 个索引**（{expl} 显式 + {auto} autoindex）/ "
      f"{views} 视图 / `user_version={uv}`。逐表字段与行数见 [`database.md`](database.md)。")
except Exception as e:                                     # noqa: BLE001
    w(f"数据库盘点失败：`{e}`")
w("")

# ══════════════════════════════════════════════════════════════════════
# 落盘
# ══════════════════════════════════════════════════════════════════════
text = "\n".join(out) + "\n"
if "--write" in sys.argv:
    DOC.parent.mkdir(parents=True, exist_ok=True)
    with io.open(DOC, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("已写入", DOC)
    print(f"  {len(out)} 行 / {len(text.encode('utf-8'))} 字节")
else:
    print(text)
