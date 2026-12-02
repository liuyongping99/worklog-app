# -*- coding: utf-8 -*-
"""一次性盘点脚本（2026-11-30 · v2）：静态统计端点数与页面清单。

比上一个脚本更进一步：**不碰数据库**，纯 AST 解析 blueprints/ 下的路由装饰器，
统计每个蓝图的端点数 + 页面路由（GET 且不是 /api/）。

用法：
    python tools/_help_page_inventory.py
"""
import ast
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BP_DIR = ROOT / 'blueprints'
# url_map 统计要 import app（会跑 init_db）→ 用**一次性空库**，绝不碰生产库
SCRATCH_DB = ROOT / '_inventory_scratch.db'


def _routes_of(path):
    """返回 [(func_name, [rule, ...], methods)]"""
    tree = ast.parse(path.read_text(encoding='utf-8'))
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        rules, methods = [], set()
        for dec in node.decorator_list:
            if not isinstance(dec, ast.Call):
                continue
            f = dec.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', '')
            if name != 'route':
                continue
            if dec.args and isinstance(dec.args[0], ast.Constant):
                rules.append(dec.args[0].value)
            for kw in dec.keywords:
                if kw.arg == 'methods' and isinstance(kw.value, (ast.List, ast.Tuple)):
                    methods |= {e.value for e in kw.value.elts
                                if isinstance(e, ast.Constant)}
        if rules:
            out.append((node.name, rules, methods or {'GET'}))
    return out


def main():
    total_ep = 0
    pages = []
    api = 0
    print('=== 蓝图端点 ===')
    for f in sorted(BP_DIR.glob('*.py')):
        rs = _routes_of(f)
        if not rs:
            continue
        total_ep += len(rs)
        n_page = 0
        for name, rules, methods in rs:
            for r in rules:
                if r.startswith('/api/'):
                    api += 1
                elif 'GET' in methods:
                    n_page += 1
                    pages.append((f.stem, r))
        print('  %-28s %3d 端点（其中页面 %2d）' % (f.name, len(rs), n_page))

    print('\n总端点（含多规则）：%d ；REST API 规则：%d ；页面路由：%d'
          % (total_ep, api, len(pages)))

    print('\n=== 页面路由清单 ===')
    for mod, r in sorted(pages, key=lambda x: x[1]):
        print('  %-46s [%s]' % (r, mod))

    print('\n=== url_map 口径（CLAUDE.md「路由结构」用这个）===')
    os.environ['WORKLOG_DB'] = str(SCRATCH_DB)
    sys.path.insert(0, str(ROOT))
    from app import create_app
    app = create_app()
    rules = list(app.url_map.iter_rules())
    # ⚠️ Flask 会给每条 rule **自动补** HEAD（GET 时）和 OPTIONS。
    #    CLAUDE.md「路由结构」的口径是**装饰器里显式声明的方法数**，
    #    所以这里要把自动补的两个扣掉，只算显式声明的。
    methods = 0
    for r in rules:
        ms = set(r.methods or ())
        ms.discard('HEAD')
        ms.discard('OPTIONS')
        methods += len(ms)
    print('  rule 数 = %d ；显式端点方法数 = %d ；Blueprint 实例 = %d'
          % (len(rules), methods, len(app.blueprints)))
    try:
        SCRATCH_DB.unlink()
    except OSError:
        pass


if __name__ == '__main__':
    main()
