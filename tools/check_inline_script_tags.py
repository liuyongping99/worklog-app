"""全站「内联 <script> 块语法」体检(阶段 9 · 2026-11-21 新增,长期守门)。

背景(真实事故):
    阶段 9 在 `templates/_stock_posting_modal.html` 的 JS 注释里写了
    一行示例 `<script>window.STOCK_BIZ = ...;</script>`。
    HTML 解析器在 script 元素内遇到 `</script>` 就**提前截断整个脚本块**,
    后面的 JS 全部不执行 —— 页面不报错、按钮点了没反应,
    只在控制台留一条 SyntaxError。当时把**三个页面**
    (出货 / 装柜 / 入库)的过账弹框整块打挂了。

检测方式(以「浏览器真正执行的那段 JS」为准):
    ① 渲染真实页面(Flask test_client)→ 按 HTML 语义切出每个内联 script 元素
       —— 即 `<script ...>` 到**第一个** `</script>` 之间的内容;
    ② 对每块跑 `node --check` → 有语法错误 = 该块不会执行 = 功能静默失效;
    ③ 额外静态扫:内联块内出现字面量 `</script` → 截断信号。

用法:
    python tools/check_inline_script_tags.py            # 全站体检
    python tools/check_inline_script_tags.py --pages /shipping-records,/loading-orders
退出码: 0 = 干净; 1 = 有问题
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# ⚠️ 用**独立**的体检库,绝不碰生产 worklog.db。
#    名字别带阶段号 —— 这是长期守门工具,下个阶段还得能直接跑。
#    `*.db` 已在 .gitignore 里。
os.environ.setdefault('WORKLOG_DB', str(ROOT / '_inline_check.db'))
sys.path.insert(0, str(ROOT))

SCRIPT_OPEN = re.compile(r'<script(?![^>]*\ssrc=)([^>]*)>', re.I)
CLOSE = re.compile(r'</script\s*>', re.I)

# 移动端页面免登录但要能渲染;库存相关页面需要 operator_id
LOGIN_FREE = ('/m/', '/static', '/login')


def _all_pages():
    """从 app.url_map 取出所有可 GET 的页面路由(去重、去静态/接口)。"""
    from app import create_app
    app = create_app()
    pages = []
    for rule in app.url_map.iter_rules():
        if 'GET' not in (rule.methods or set()):
            continue
        p = str(rule.rule)
        if p.startswith('/api/') or p.startswith('/static') or p == '/upload/<path:filename>':
            continue
        # 带参数占位符的路由:填个样例值
        p = re.sub(r'<int:\w+>', '1', p)
        p = re.sub(r'<\w+:\w+>', '1', p)
        if '<' in p:
            continue
        pages.append(p)
    return sorted(set(pages))


def _operator_id():
    """取一个**真实存在**的操作员 id。

    ⚠️ 别硬编码某个 id —— 换一台机器 / 换一份库,那个 id 可能根本不存在,
    页面上「当前操作员」就会是空的,渲染出来的页面与真实使用场景不一样。
    """
    try:
        import sqlite3
        conn = sqlite3.connect(os.environ['WORKLOG_DB'])
        try:
            row = conn.execute(
                "SELECT id FROM staff WHERE status=1 OR status IS NULL ORDER BY id LIMIT 1"
            ).fetchone()
            if row:
                return int(row[0])
        finally:
            conn.close()
    except Exception:
        pass
    return 1


def _render(page):
    from app import create_app
    app = create_app()
    c = app.test_client()
    if not page.startswith(LOGIN_FREE):
        with c.session_transaction() as sess:
            sess['operator_id'] = _operator_id()
    try:
        r = c.get(page)
        return r.status_code, r.get_data(as_text=True)
    except Exception as e:                    # 页面自身报错也算问题,别吞
        return 599, f'__RENDER_ERROR__ {type(e).__name__}: {e}'


def check_rendered(page):
    """返回 [(块号, 行号, 消息)]。"""
    problems = []
    code, html = _render(page)
    if code >= 500 or html.startswith('__RENDER_ERROR__'):
        return code, [(0, 0, f'页面渲染失败 HTTP {code}: {html[:200]}')]
    blocks = []
    pos = 0
    while True:
        m = SCRIPT_OPEN.search(html, pos)
        if not m:
            break
        start = m.end()
        c = CLOSE.search(html, start)
        if not c:
            problems.append((0, html[:m.start()].count('\n') + 1, 'script 块没有闭合标签'))
            break
        block = html[start:c.start()]
        blocks.append((html[:m.start()].count('\n') + 1, block))
        if '</script' in block.lower():
            problems.append((len(blocks), html[:start].count('\n') + 1,
                             '内联脚本块内出现字面量 </script —— 浏览器会提前截断该块'))
        pos = c.end()

    tmp = Path(tempfile.mkdtemp(prefix='inl_'))
    for i, (line_no, block) in enumerate(blocks, 1):
        if not block.strip():
            continue
        f = tmp / f'b{i}.js'
        f.write_text(block, encoding='utf-8')
        p = subprocess.run(['node', '--check', str(f)], capture_output=True,
                           text=True, encoding='utf-8', errors='replace')
        if p.returncode != 0:
            err = (p.stderr or '').strip()
            err_lines = [x for x in err.splitlines() if x.strip()]
            msg = err_lines[1] if len(err_lines) > 1 else (err_lines[0] if err_lines else '语法错误')
            m = re.search(r':(\d+)\s*$', err_lines[0]) if err_lines else None
            bl = int(m.group(1)) if m else 0
            problems.append((i, line_no + bl, f'JS 语法错误: {msg}'))
    return code, problems


def main():
    args = sys.argv[1:]
    if '--pages' in args:
        pages = args[args.index('--pages') + 1].split(',')
    else:
        pages = _all_pages()
    total = 0
    checked = 0
    for page in pages:
        code, probs = check_rendered(page)
        checked += 1
        if probs:
            print(f'\n[FAIL] {page}  (HTTP {code})')
            for blk, ln, msg in probs:
                total += 1
                print(f'    块#{blk} 行 {ln}: {msg}')
    print(f'\n体检 {checked} 个页面,问题 {total} 处')
    return 1 if total else 0


if __name__ == '__main__':
    sys.exit(main())
