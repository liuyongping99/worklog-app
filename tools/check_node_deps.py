#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""守门:node 依赖声明的可复现性。

背景(2026-12-26)
-----------------
本项目前端**零构建步骤** —— 没有 webpack / vite / npm 运行时依赖,前端产物全是
手写 CSS + 原生 JS,改完刷新即生效。`node_modules/` 从来被当成「历史残留」,
.gitignore 里直接忽略,**仓库里没有 package.json / package-lock.json**。

但 `tests/` 下有 18 个 jsdom 契约脚本 `require('jsdom')` —— 它们是 L3 全量回归
里前端契约的唯一防回归手段。也就是说:

    **这块覆盖完全依赖某台机器上碰巧存在的 node_modules,且没人说得清该装哪个版本。**

换机 / 重装 / 清理工作区 → 这 18 个脚本静默失效或 ImportError,
L3 直接少一大块覆盖,而且不报错(只是「没测」)。

本脚本把这些隐式前提全部变成显式声明 + 守门:

  1. package.json 存在、private、声明了 jsdom 且版本是**精确版本**(不带 ^ ~ 等)
  2. package-lock.json 存在、lockfileVersion >= 2、根 devDependencies 与 package.json 一致
  3. lock 里 node_modules/jsdom 的版本 == 声明版本
  4. node_modules/ 仍在 .gitignore 里(别把依赖树提交进仓库)
  5. 本机若装了 node_modules → 实际安装版本 == 声明版本,且能被 require
  6. 每个 jsdom 脚本都有归属:
       - 非 CLI 脚本 → 必须被 tests/test_jsdom_contracts.py 自动发现并跑
       - CLI 脚本(用 process.argv[2] 收参数)→ 必须被某个 tests/*.py 显式引用
  7. tests/test_jsdom_contracts.py 自己必须被登记进某个 tests/l3_shard_*.txt
     —— 否则「新加的守门」根本没人跑(这就是本脚本要防的那类空转)

用法:
    python tools/check_node_deps.py            # 全查(本机有 node_modules 时多查安装态)
    python tools/check_node_deps.py --repo-only  # 只查仓库内可判定的部分(CI 上用)

退出码:0 = 通过;1 = 有问题(逐条打印)。
纯标准库,不 import node —— CI 的 ubuntu runner 上没装 node 也能跑。
"""
from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS_DIR = os.path.join(ROOT, "tests")
NODE_MODULES = os.path.join(ROOT, "node_modules")

# 需要 node + jsdom 的脚本集合(自动发现,别手写清单 —— 手写清单迟早漏)
JSDOM_REQUIRE_RE = re.compile(r"require\(\s*['\"]jsdom['\"]\s*\)")
CLI_ARG_RE = re.compile(r"process\.argv\s*\[\s*2\s*\]")


def _strip_line_comment(line: str) -> str:
    """去掉一行里的 `//` 注释(字符串里的 `//` 不算,如 'http://x')。"""
    in_s = None  # 当前所在字符串的引号字符
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if in_s:
            if ch == "\\":
                i += 2
                continue
            if ch == in_s:
                in_s = None
            i += 1
            continue
        if ch in ('"', "'", "`"):
            in_s = ch
            i += 1
            continue
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            return line[:i] + " " * (n - i)
        i += 1
    return line


def strip_js_comments(src: str) -> str:
    r"""把 JS 注释抹成空格(保留行数与列位),字符串字面量原样保留。

    为什么需要:识别「这个脚本是不是 CLI 型」「它用没用 jsdom」靠的是**代码**,
    但注释里经常白纸黑字写着 `require('jsdom')` 或 `process.argv[2]`(说明用法),
    朴素正则会把注释当代码 —— 实测就因此把套件入口 `tests/run_jsdom_suite.js`
    误判成「CLI 型且没人调用」的孤儿。

    ⚠️ 为什么是**逐行**而不是逐字符:JS 的正则字面量里可以带引号 ——
    `/require\(\s*['"]jsdom['"]\s*\)/` 这行里的引号是**不成对**的,
    逐字符状态机会在此进入字符串态再也没出来 → 后面的注释全都不被剥离。
    逐行处理时引号状态每行重置,正则字面量那行顶多让本行的 `//` 判定失准,
    不会污染后面的行。

    规则:块注释 `/* */` 与行注释 `//` 抹成空格;字符串内的 `//` 不当注释。
    """
    src = re.sub(
        r"/\*.*?\*/",
        lambda m: re.sub(r"[^\n]", " ", m.group(0)),
        src,
        flags=re.S,
    )
    return "\n".join(_strip_line_comment(line) for line in src.split("\n"))


class Result:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.oks: list[str] = []
        self.skips: list[str] = []

    def ok(self, msg: str) -> None:
        self.oks.append(msg)

    def err(self, msg: str) -> None:
        self.errors.append(msg)

    def skip(self, msg: str) -> None:
        self.skips.append(msg)

    def report(self) -> int:
        for m in self.oks:
            print("  OK   " + m)
        for m in self.skips:
            print("  SKIP " + m)
        for m in self.errors:
            print("  FAIL " + m)
        print()
        if self.errors:
            print("❌ node 依赖守门失败:%d 项" % len(self.errors))
            return 1
        print("✅ node 依赖守门通过")
        return 0


def _read_json(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _is_exact_version(v: str) -> bool:
    """精确版本:不带 ^ ~ > < = x 范围。"""
    return bool(re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-]+)?", v or ""))


def check_package_json(r: Result) -> str | None:
    p = os.path.join(ROOT, "package.json")
    if not os.path.exists(p):
        r.err("缺 package.json —— 仓库必须声明测试期依赖(jsdom),否则这块覆盖不可复现")
        return None
    try:
        data = _read_json(p)
    except Exception as e:  # noqa: BLE001
        r.err("package.json 解析失败:%s" % e)
        return None

    if data.get("private") is not True:
        r.err("package.json 缺 \"private\": true —— 这是内部项目,不许被误发到 npm")

    deps = data.get("devDependencies") or {}
    if "jsdom" not in deps:
        r.err("package.json 的 devDependencies 里没有 jsdom")
        return None
    ver = str(deps["jsdom"])
    if not _is_exact_version(ver):
        r.err("jsdom 版本必须锁死成精确版本(当前 %r)—— 用 ^ / ~ 会让「昨天能跑今天不能跑」" % ver)
    else:
        r.ok("package.json 声明 jsdom@%s(精确版本)" % ver)

    engines = (data.get("engines") or {}).get("node")
    if not engines:
        r.skip("package.json 未声明 engines.node(jsdom 29 要求 node >= 20.19)")
    else:
        r.ok("package.json 声明 engines.node = %s" % engines)
    return ver


def check_lockfile(r: Result, declared: str | None) -> None:
    p = os.path.join(ROOT, "package-lock.json")
    if not os.path.exists(p):
        r.err("缺 package-lock.json —— 必须锁死依赖树,否则 npm ci 装出来的版本可能不同")
        return
    try:
        lock = _read_json(p)
    except Exception as e:  # noqa: BLE001
        r.err("package-lock.json 解析失败:%s" % e)
        return

    lfv = lock.get("lockfileVersion")
    if not isinstance(lfv, int) or lfv < 2:
        r.err("package-lock.json 的 lockfileVersion=%r,应为 >= 2" % lfv)
    else:
        r.ok("package-lock.json lockfileVersion=%d" % lfv)

    root = (lock.get("packages") or {}).get("") or {}
    lock_declared = (root.get("devDependencies") or {}).get("jsdom")
    if declared and lock_declared != declared:
        r.err("package-lock.json 根声明的 jsdom(%r)与 package.json(%r)不一致 —— 跑 `npm install --package-lock-only` 重新生成" % (lock_declared, declared))
    elif declared:
        r.ok("package-lock.json 与 package.json 的 jsdom 声明一致(%s)" % declared)

    entry = (lock.get("packages") or {}).get("node_modules/jsdom")
    if not entry:
        r.err("package-lock.json 里没有 node_modules/jsdom 条目")
        return
    if declared and entry.get("version") != declared:
        r.err("lock 里 jsdom 实为 %r,与声明的 %r 不一致" % (entry.get("version"), declared))
    else:
        r.ok("package-lock.json 锁定 jsdom@%s" % entry.get("version"))
    if not entry.get("resolved") or not entry.get("integrity"):
        r.err("package-lock.json 的 jsdom 条目缺 resolved/integrity —— 装不了或无法校验完整性")


def check_gitignore(r: Result) -> None:
    p = os.path.join(ROOT, ".gitignore")
    if not os.path.exists(p):
        r.err("缺 .gitignore")
        return
    with open(p, "r", encoding="utf-8", errors="replace") as f:
        content = f.read()
    if re.search(r"(?m)^\s*node_modules/?\s*$", content):
        r.ok(".gitignore 忽略 node_modules/(依赖树不进仓库)")
    else:
        r.err(".gitignore 没有忽略 node_modules/ —— 别把依赖树提交进仓库")


def check_installed(r: Result, declared: str | None) -> None:
    """本机安装态检查(没装 node_modules 时跳过 —— CI 的 ubuntu runner 就是这种)。"""
    pj = os.path.join(NODE_MODULES, "jsdom", "package.json")
    if not os.path.exists(pj):
        r.skip("本机未安装 node_modules/jsdom —— 跑 `npm ci` 后可复现(声明与 lock 已就位)")
        return
    try:
        installed = _read_json(pj).get("version")
    except Exception as e:  # noqa: BLE001
        r.err("读 node_modules/jsdom/package.json 失败:%s" % e)
        return
    if declared and installed != declared:
        r.err("实际安装的 jsdom(%s)与声明的(%s)不一致 —— 跑 `npm ci` 对齐" % (installed, declared))
    else:
        r.ok("已安装 jsdom@%s(与声明一致)" % installed)


def _jsdom_scripts() -> list[tuple[str, str]]:
    out = []
    if not os.path.isdir(TESTS_DIR):
        return out
    for name in sorted(os.listdir(TESTS_DIR)):
        if not name.endswith(".js"):
            continue
        path = os.path.join(TESTS_DIR, name)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                src = f.read()
        except OSError:
            continue
        if JSDOM_REQUIRE_RE.search(strip_js_comments(src)):
            out.append((name, src))
    return out


def _referenced_in_py(basename: str, exclude: set[str]) -> list[str]:
    hits = []
    for name in sorted(os.listdir(TESTS_DIR)):
        if not name.endswith(".py"):
            continue
        if name in exclude:
            continue
        path = os.path.join(TESTS_DIR, name)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                src = f.read()
        except OSError:
            continue
        if basename in src:
            hits.append(name)
    return hits


def check_script_ownership(r: Result) -> None:
    """每个 jsdom 脚本都要有归属 —— 别让它们悄悄变成没人跑的孤儿。

    背景:2026-12-26 实测发现 9 个 jsdom 脚本从未被任何 pytest / workflow 引用
    (ai_batch_add_contract / product_row_helpers_contract / record_note_modal_contract /
    products_category_dup_check / test_button_height / test_eco_row /
    test_shipping_overlay / test_stock_zero_tree_scroll / test_warning_fold),
    其中 test_shipping_overlay.js 还早就失效了(读错了模板文件,函数已搬进共享 include)。
    契约写了但没人跑 = 契约不存在。
    """
    auto_file = "test_jsdom_contracts.py"
    auto_path = os.path.join(TESTS_DIR, auto_file)
    scripts = _jsdom_scripts()
    if not scripts:
        r.skip("tests/ 下没有 require('jsdom') 的脚本")
        return

    if not os.path.exists(auto_path):
        r.err("缺 %s —— 非 CLI 的 jsdom 脚本靠它自动发现并执行" % auto_file)
        return
    r.ok("%s 存在(自动发现 %d 个 jsdom 脚本)" % (auto_file, len(scripts)))

    for name, src in scripts:
        if CLI_ARG_RE.search(strip_js_comments(src)):
            # 命令行型:需要外部传 HTML 文件,由专门的 pytest 显式调用
            refs = _referenced_in_py(name, exclude={auto_file})
            if refs:
                r.ok("%s 是 CLI 型,由 %s 调用" % (name, ", ".join(refs)))
            else:
                r.err("%s 是 CLI 型(读 process.argv[2])却没有任何 pytest 引用它 —— 永远不会被执行" % name)
        else:
            # 普通型:由 test_jsdom_contracts.py 自动发现并跑
            r.ok("%s 由 %s 自动执行" % (name, auto_file))


def check_shard_registration(r: Result) -> None:
    """守门本身也要有人跑 —— 否则又是「写了个防复发机制但没人触发」。"""
    target = "tests/test_jsdom_contracts.py"
    shard_files = sorted(
        os.path.join(TESTS_DIR, f) for f in os.listdir(TESTS_DIR) if f.startswith("l3_shard_") and f.endswith(".txt")
    )
    if not shard_files:
        r.err("找不到 tests/l3_shard_*.txt —— L3 分片清单不见了")
        return
    for path in shard_files:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        if target in content:
            r.ok("%s 已登记进 %s" % (target, os.path.basename(path)))
            return
    r.err("%s 没登记进任何 L3 分片 —— 它不会被执行(等于没写)" % target)


def main() -> int:
    repo_only = "--repo-only" in sys.argv
    r = Result()
    print("=== node 依赖声明守门 ===")
    declared = check_package_json(r)
    check_lockfile(r, declared)
    check_gitignore(r)
    if not repo_only:
        check_installed(r, declared)
    check_script_ownership(r)
    check_shard_registration(r)
    return r.report()


if __name__ == "__main__":
    sys.exit(main())
