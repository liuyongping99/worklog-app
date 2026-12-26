#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""jsdom 前端契约脚本的**统一执行器**(2026-12-26 新增)。

背景
----
`tests/` 下有 18 个 jsdom 契约脚本 —— 它们是前端契约(叠加层取值 / XSS 防护 /
按钮高度 / 折叠警告 / 共享商品行工具 / 备注弹框 / AI 批量添加 …)的**唯一**防回归手段。
但在这个文件出现之前:

  1. 仓库长期**没有 package.json / package-lock.json**,`node_modules/` 被当成
     「历史残留」直接忽略 —— 谁也说不清该装哪个 jsdom 版本,换机即静默失去这整块覆盖;
  2. 其中 **9 个脚本从未被任何 pytest / workflow 引用**:
     `ai_batch_add_contract` / `product_row_helpers_contract` /
     `products_category_dup_check` / `record_note_modal_contract` /
     `test_button_height` / `test_eco_row` / `test_shipping_overlay` /
     `test_stock_zero_tree_scroll` / `test_warning_fold`
     —— 契约写了但没人跑 = 契约不存在。
     其中 `test_shipping_overlay.js` 还**早就失效了**:它读 `templates/shipping-records.html`,
     而那 4 个函数早已搬进三页共享的 `templates/_record_image_script.html`,
     脚本直接 `exit 1`;因为没人调用它,一直没人发现。

本文件做三件事:

  1. **自动发现** `tests/*.js` 里所有 `require('jsdom')` 且**非 CLI 型**的脚本,
     逐个用 `node` 跑,断言退出码 0 —— 孤儿脚本从此有人跑;
  2. **反向守门**:CLI 型脚本(读 `process.argv[2]` 收 HTML 文件参数)必须被某个
     `tests/*.py` 显式引用,否则它同样永远不会被执行;
  3. **发现器自检**:断言自动发现的脚本数不为 0 —— 防止「正则写坏 → 发现 0 个 → 全绿」。

配套(声明层守门,跑在 L1 静态闸门):
    `tools/check_node_deps.py` —— 校验 package.json / package-lock.json / 版本一致 / 孤儿归属。

⚠️ 本文件属 L3(需要 node + node_modules/jsdom),**不进 L2 清单**:
   L2 跑在 GitHub 托管的 ubuntu 上,没有 node、也不该装 jsdom。
"""
from __future__ import annotations

import functools
import os
import re
import shutil
import subprocess

import pytest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TESTS_DIR)

# 「这个脚本用了 jsdom」
JSDOM_REQUIRE_RE = re.compile(r"require\(\s*['\"]jsdom['\"]\s*\)")
# 「这个脚本是 CLI 型」—— 需要外部传 HTML 文件路径,不能无参直接跑
CLI_ARG_RE = re.compile(r"process\.argv\s*\[\s*2\s*\]")

# 单个脚本的跑批超时(jsdom 起 DOM 不慢,3 分钟足够;超了就是卡死)
SCRIPT_TIMEOUT = 180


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


def _strip_js_comments(src: str) -> str:
    r"""把 JS 注释抹成空格(保留行数与列位),字符串字面量原样保留。

    为什么需要:识别「是不是 CLI 型」「用没用 jsdom」靠的是**代码**,
    但注释里常白纸黑字写着 `require('jsdom')` / `process.argv[2]`(说明用法)——
    朴素正则会把注释当代码。实测就因此把套件入口 `tests/run_jsdom_suite.js`
    误判成「CLI 型且没人调用」的孤儿。

    ⚠️ 为什么**逐行**而不是逐字符:JS 的正则字面量里可以带引号 ——
    `/require\(\s*['"]jsdom['"]\s*\)/` 这行里的引号**不成对**,
    逐字符状态机会在此进入字符串态再也没出来 → 后面的注释全都不被剥离。
    逐行处理时引号状态每行重置,正则字面量那行顶多让本行的 `//` 判定失准。

    与 `tools/check_node_deps.py` 的同名函数保持一致(两边规则必须一样)。
    """
    src = re.sub(
        r"/\*.*?\*/",
        lambda m: re.sub(r"[^\n]", " ", m.group(0)),
        src,
        flags=re.S,
    )
    return "\n".join(_strip_line_comment(line) for line in src.split("\n"))


def _discover() -> list[tuple[str, bool]]:
    """返回 [(脚本名, 是否 CLI 型)]。自动发现,别手写清单 —— 手写清单迟早漏。"""
    out: list[tuple[str, bool]] = []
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
        code = _strip_js_comments(src)
        if JSDOM_REQUIRE_RE.search(code):
            out.append((name, bool(CLI_ARG_RE.search(code))))
    return out


SCRIPTS = _discover()
AUTO_SCRIPTS = [n for n, is_cli in SCRIPTS if not is_cli]
CLI_SCRIPTS = [n for n, is_cli in SCRIPTS if is_cli]

NODE = shutil.which("node")


@functools.lru_cache(maxsize=1)
def _node_env_ok() -> tuple[bool, str]:
    """node 在不在 + jsdom 装没装。

    ⚠️ 「jsdom 没装」要**报错**而不是跳过 —— 那正是本文件要防的失效模式:
    声明了依赖却没装,jsdom 契约会静默失去覆盖。修法是 `npm ci`。
    """
    if NODE is None:
        return False, "node 不可用(PATH 里找不到 node)"
    try:
        proc = subprocess.run(
            [NODE, "-e", "require('jsdom')"],
            capture_output=True,
            cwd=REPO_ROOT,
            timeout=60,
        )
    except Exception as exc:  # noqa: BLE001
        return False, "node -e \"require('jsdom')\" 执行异常:%s" % exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        return False, (
            "jsdom 没装或装坏了 —— 跑 `npm ci`(依赖已在 package-lock.json 里锁死)。\n"
            "  node 报错:%s" % (err or "(无 stderr)")
        )
    return True, ""


@pytest.mark.parametrize("script", AUTO_SCRIPTS, ids=lambda s: s)
def test_jsdom_script(script: str) -> None:
    """每个非 CLI 型 jsdom 契约脚本都必须跑通(退出码 0)。"""
    if NODE is None:
        pytest.skip("node 不可用 —— 跳过 jsdom 契约(需 Node ≥ 20.19)")

    ok, why = _node_env_ok()
    if not ok:
        if "node 不可用" in why:
            pytest.skip(why)
        pytest.fail(why)

    proc = subprocess.run(
        [NODE, os.path.join("tests", script)],
        capture_output=True,
        cwd=REPO_ROOT,
        timeout=SCRIPT_TIMEOUT,
    )
    if proc.returncode != 0:
        out = proc.stdout.decode("utf-8", errors="replace")
        err = proc.stderr.decode("utf-8", errors="replace")
        pytest.fail(
            "%s 退出码 %d\n--- STDOUT ---\n%s\n--- STDERR ---\n%s"
            % (script, proc.returncode, out[-4000:], err[-4000:])
        )


def test_discovery_is_not_empty() -> None:
    """发现器自检 —— 防止「正则写坏 → 发现 0 个 → 一片全绿」。"""
    assert len(AUTO_SCRIPTS) >= 8, (
        "自动发现到的非 CLI jsdom 脚本只有 %d 个(期望 ≥ 8)。"
        "发现器可能坏了 —— 检查 JSDOM_REQUIRE_RE / CLI_ARG_RE,或确认脚本没被挪走。"
        % len(AUTO_SCRIPTS)
    )
    assert len(SCRIPTS) >= 10, (
        "自动发现到的 jsdom 脚本只有 %d 个(期望 ≥ 10)。发现器可能坏了。" % len(SCRIPTS)
    )


def test_cli_scripts_are_owned_by_a_pytest() -> None:
    """CLI 型脚本(收 HTML 文件参数)必须被某个 tests/*.py 显式调用。

    它们没法被自动发现器无参执行,所以「有没有人管」只能靠静态归属检查兜住。
    """
    if not CLI_SCRIPTS:
        pytest.skip("当前没有 CLI 型 jsdom 脚本")
    py_files = [f for f in sorted(os.listdir(TESTS_DIR)) if f.endswith(".py")]
    orphans = []
    for script in CLI_SCRIPTS:
        owners = []
        for py in py_files:
            if py == os.path.basename(__file__):
                continue
            path = os.path.join(TESTS_DIR, py)
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    src = f.read()
            except OSError:
                continue
            if script in src:
                owners.append(py)
        if not owners:
            orphans.append(script)
        else:
            print("%s <- %s" % (script, ", ".join(owners)))
    assert not orphans, (
        "这些 CLI 型 jsdom 脚本没有任何 pytest 引用它们 —— 永远不会被执行:\n  %s"
        % "\n  ".join(orphans)
    )


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
