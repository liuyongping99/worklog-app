# -*- coding: utf-8 -*-
"""L2 清单（tests/ci_manifest.txt）条目存在性自检。

为什么必须有这个检查
--------------------
2026-12-15 10:45 的 commit 345fdcc 把 ``tests/test_eco_pangburger_redstamp_routing.py``
里的用例从 ``test_7p_eco_pangburger_keeps_form_nolines`` 改名为
``test_7p_eco_pangburger_routes_to_redstamp``（更正「7P 环保磅布三文治走 redstamp
而非 form_nolines」），但 ``tests/ci_manifest.txt`` 没同步。

⚠️ 后果比"少跑一条"严重得多：**pytest 遇到不存在的 nodeid 会直接 abort 整场收集**
（``ERROR: not found: ...`` → ``no tests ran`` → 退出码 4），于是 627 条清单
**一条都没跑**，L2 闸门却以"红"的形式呈现，看起来像"有东西坏了"，
实际是"什么都没检查"。从 12-15 10:45 到 12-16 18:38 连续 9 次 push 全是这个状态。

所以：清单漂移必须在 **pytest 开跑之前**被拦下来，且报错要能直接指出
「文件没了 / 类没了 / 方法被改名了（附候选名）」，而不是 pytest 那句干巴巴的
``not found``。

判定方式
--------
用 AST 静态解析每个 nodeid 指向的测试文件，不导入、不执行任何被测代码
（被测文件可能有重依赖副作用，静态解析最安全也最快）：

  * ``tests/x.py``                      → 文件存在即可
  * ``tests/x.py::Cls``                 → 文件里有这个类
  * ``tests/x.py::Cls::meth``           → 类里有这个方法（支持同文件内基类继承）
  * ``tests/x.py::func[param]``         → 模块级函数（pytest.mark.parametrize 产物）

「类存在但方法找不到」= 用例被改名 = 本工具要抓的主要漂移形态；
此时用 difflib 给出最接近的候选名，直接可抄。

无法静态判定的情形（类的基类来自本文件之外，方法可能在别处继承）
→ 归为 ``unverified``，**不算失败**，但会在 --verbose 里列出，避免误伤。

用法
----
    python tools/check_ci_manifest.py            # 校验，有漂移则退出码 1
    python tools/check_ci_manifest.py --verbose  # 额外列出 unverified 条目
    python tools/check_ci_manifest.py --json     # 机器可读输出

在 CI 里：L1 静态闸门与 L2 逻辑闸门都会先跑它（见 .github/workflows/）。
"""
import argparse
import ast
import difflib
import json
import os
import sys

# 守门脚本输出适配：中文 Windows 控制台默认 GBK，emoji 会抛 UnicodeEncodeError。
# 详见 tools/_console.py 的说明（CI 靠 PYTHONIOENCODING 规避，本机裸跑要自己兜）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _console import setup_console  # noqa: E402

setup_console()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, 'tests', 'ci_manifest.txt')

# 这些基类名视为「通用基类」：定义在标准库/pytest 里，
# 它们身上只有 assertXxx 之类、没有测试方法，
# 所以「子类方法找不到」仍然判定为 missing（而不是 unverified）。
#
# ⚠️ 别把 unittest.TestCase 当成"未知的外部基类"——2026-12-16 第一版就踩了这个坑：
# `class X(unittest.TestCase)` 的方法被改名后，工具误判成"静态无法判定"，
# 于是坏条目被降级成 warning、工具反而放行了它。unittest 用例占了清单的大头，
# 一旦降级这条检查就形同虚设。
_BUILTIN_BASES = {
    'object', 'TestCase', 'unittest.TestCase', 'IsolatedAsyncioTestCase',
    'pytest', 'pytestmark',
}


# ── 清单读取 ────────────────────────────────────────────────────────────
def read_entries(manifest_path=MANIFEST):
    """读清单 → [(行号, nodeid)]。空行与 # 注释行跳过。

    ⚠️ 保留行首的 UTF-8 BOM（\\ufeff）不剥离：带 BOM 的首行 nodeid
    pytest 匹配不到，会和"用例被改名"一样直接 abort 整场收集。
    必须在清单层就报出来，而不是等 pytest 说 "not found"。
    """
    entries = []
    with open(manifest_path, encoding='utf-8') as f:
        for lineno, raw in enumerate(f, 1):
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            entries.append((lineno, line))
    return entries


# ── 单文件 AST 解析（带缓存）────────────────────────────────────────────
_FILE_CACHE = {}


def parse_file(rel_path):
    """解析测试文件 → {'classes': {类名: {'methods': set, 'bases': set}},
                         'funcs': set}；文件不存在返回 None。"""
    if rel_path in _FILE_CACHE:
        return _FILE_CACHE[rel_path]
    abs_path = os.path.join(ROOT, rel_path.replace('/', os.sep))
    if not os.path.exists(abs_path):
        _FILE_CACHE[rel_path] = None
        return None
    with open(abs_path, encoding='utf-8', errors='replace') as f:
        tree = ast.parse(f.read(), filename=abs_path)
    classes, funcs = {}, set()
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            methods = set()
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    methods.add(sub.name)
            bases = set()
            for b in node.bases:
                bases.add(_base_name(b))
            classes[node.name] = {'methods': methods, 'bases': bases}
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs.add(node.name)
    info = {'classes': classes, 'funcs': funcs}
    _FILE_CACHE[rel_path] = info
    return info


def _base_name(node):
    """取基类表达式的名字（ast.Attribute 取 attr，ast.Name 取 id）。"""
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return ''


def _resolve_method(classes, cls_name, method, _depth=0):
    """在类（含同文件内基类链）里找方法。返回 'found' / 'missing' / 'unverified'。"""
    if _depth > 5:
        return 'unverified'
    info = classes.get(cls_name)
    if info is None:
        return 'missing'
    if method in info['methods']:
        return 'found'
    # 同文件内的基类链
    for base in info['bases']:
        if base in classes:
            res = _resolve_method(classes, base, method, _depth + 1)
            if res != 'missing':
                return res
    # 真正的外部自定义基类 → 静态判不了（方法可能继承自别的模块）
    external = [b for b in info['bases']
                if b and b not in classes and b not in _BUILTIN_BASES]
    if external:
        return 'unverified'
    return 'missing'


# ── 校验主体 ────────────────────────────────────────────────────────────
def validate_manifest(manifest_path=MANIFEST):
    """校验清单全部条目。

    返回 dict：
      {'total': int, 'invalid': [ {...} ], 'unverified': [ {...} ]}
    invalid 每条含 kind / entry / lineno / reason / suggestions
    """
    invalid, unverified = [], []
    entries = read_entries(manifest_path)

    for lineno, nodeid in entries:
        if nodeid.startswith('﻿'):
            invalid.append({
                'kind': 'bom', 'entry': nodeid, 'lineno': lineno,
                'reason': '清单首行带 UTF-8 BOM：pytest 匹配不到这个 nodeid，'
                          '同样会 abort 整场收集',
                'suggestions': ['去掉 BOM 后重存（Python: open(p,"w",encoding="utf-8")）'],
            })
            continue
        parts = nodeid.split('::')
        rel = parts[0]
        info = parse_file(rel)
        if info is None:
            invalid.append({
                'kind': 'missing_file', 'entry': nodeid, 'lineno': lineno,
                'reason': '测试文件不存在: %s' % rel,
                'suggestions': _suggest_files(rel),
            })
            continue
        if len(parts) == 1:
            continue

        cls_raw = parts[1]
        cls_base = cls_raw.split('[')[0]
        classes, funcs = info['classes'], info['funcs']

        if cls_base not in classes:
            # 模块级函数（可带 parametrize id）→ 合法
            if cls_base in funcs:
                continue
            invalid.append({
                'kind': 'missing_class', 'entry': nodeid, 'lineno': lineno,
                'reason': '类不存在: %s（文件里没有同名类，也没找到同名模块级函数）' % cls_base,
                'suggestions': difflib.get_close_matches(
                    cls_base, list(classes) + list(funcs), n=3, cutoff=0.5),
            })
            continue

        if len(parts) < 3:
            continue

        meth_raw = parts[2]
        meth_base = meth_raw.split('[')[0]
        res = _resolve_method(classes, cls_base, meth_base)
        if res == 'found':
            continue
        if res == 'unverified':
            unverified.append({'entry': nodeid, 'lineno': lineno})
            continue
        invalid.append({
            'kind': 'missing_method', 'entry': nodeid, 'lineno': lineno,
            'reason': '方法不存在: %s.%s（用例很可能被改名了）'
                      % (cls_base, meth_base),
            'suggestions': difflib.get_close_matches(
                meth_base, sorted(classes[cls_base]['methods']), n=3, cutoff=0.4),
        })

    return {'total': len(entries), 'invalid': invalid, 'unverified': unverified}


def _suggest_files(rel):
    """文件被删/改名时，猜同目录下最接近的文件名。"""
    folder = os.path.dirname(rel)
    try:
        names = os.listdir(os.path.join(ROOT, folder.replace('/', os.sep)))
    except OSError:
        return []
    return difflib.get_close_matches(
        os.path.basename(rel), names, n=3, cutoff=0.4)


# ── 命令行 ──────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser(
        description='校验 L2 清单 tests/ci_manifest.txt 的条目是否都真实存在')
    ap.add_argument('--verbose', '-v', action='store_true',
                    help='额外列出静态无法判定的 unverified 条目')
    ap.add_argument('--json', dest='as_json', action='store_true',
                    help='输出 JSON（机器可读）')
    ap.add_argument('--manifest', default=MANIFEST,
                    help='清单路径（默认 tests/ci_manifest.txt）')
    args = ap.parse_args()

    if not os.path.exists(args.manifest):
        print('清单不存在: %s' % args.manifest, file=sys.stderr)
        return 2

    result = validate_manifest(args.manifest)

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print('清单条目: %d' % result['total'])
        if result['unverified']:
            print('静态无法判定(不计失败): %d' % len(result['unverified']))
            if args.verbose:
                for u in result['unverified']:
                    print('  L%-5d %s' % (u['lineno'], u['entry']))
        if result['invalid']:
            print('\n❌ 失效条目 %d 条 —— 清单与代码已漂移，'
                  'pytest 会因不存在的 nodeid 直接 abort（整场一条都不跑）：' % len(result['invalid']))
            for it in result['invalid']:
                print('  L%-5d %s' % (it['lineno'], it['entry']))
                print('         → %s' % it['reason'])
                if it['suggestions']:
                    print('         → 候选: %s' % ', '.join(it['suggestions']))
            print('\n修法二选一：')
            print('  1) 把清单里失效的 nodeid 改成实际存在的名字（推荐）')
            print('  2) 重跑生成器重建清单：python scratchtools/_screen_ci_tests.py')
            print('     （需先跑 python scratchtools/_ci_sandbox.py 建沙箱）')
        else:
            print('✅ 全部条目都真实存在')

    return 1 if result['invalid'] else 0


if __name__ == '__main__':
    sys.exit(main())
