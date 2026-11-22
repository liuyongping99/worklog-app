"""定位渲染后 HTML 里的内联 <script> 语法错误(阶段 9 浏览器实测发现的)。

背景:
    浏览器控制台报 `SyntaxError: Invalid or unexpected token` @ /shipping-records,
    行号 5596 —— 模板文件本身只有 2681 行,说明报错在**渲染后**的 HTML 里
    (含 base.html / _stock_posting_modal.html / _record_image_script.html 等 include)。
    一个内联脚本块语法错误 → **整块不执行** → 该页所有 JS 事件绑定全废。

做法:
    用 Flask test_client 渲染真实页面 → 抽出所有内联 <script> → 逐块 node --check。

用法: python tools/_find_inline_js_syntax.py
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault('WORKLOG_DB', str(ROOT / '_stage9_live.db'))
sys.path.insert(0, str(ROOT))


def render(path):
    from app import create_app
    app = create_app()
    c = app.test_client()
    with c.session_transaction() as sess:
        sess['operator_id'] = 2473          # 刘会/文员
    r = c.get(path)
    return r.status_code, r.get_data(as_text=True)


def main():
    pages = [
        '/shipping-records',
        '/loading-orders',
        '/stock',
        '/stock-zero',
    ]
    tmpdir = Path(tempfile.mkdtemp(prefix='jscheck_'))
    bad = 0
    for page in pages:
        code, html = render(page)
        blocks = re.findall(r'<script(?![^>]*\ssrc=)[^>]*>(.*?)</script>', html, re.S)
        print(f'\n=== {page}  HTTP {code}  inline blocks={len(blocks)} ===')
        for i, b in enumerate(blocks):
            if not b.strip():
                continue
            f = tmpdir / f'{page.strip("/").replace("/", "_") or "root"}_{i}.js'
            f.write_text(b, encoding='utf-8')
            p = subprocess.run(['node', '--check', str(f)],
                               capture_output=True, text=True, encoding='utf-8', errors='replace')
            if p.returncode != 0:
                bad += 1
                print(f'  [FAIL] block#{i}  ({f.name})')
                err = (p.stderr or '').strip()
                for line in err.splitlines()[:12]:
                    print('        ' + line)
                # 打印出错行附近的源码
                lines = b.splitlines()
                m = re.search(r':(\d+)\s*$', err.splitlines()[0]) if err else None
                if m:
                    ln = int(m.group(1))
                    for k in range(max(0, ln - 4), min(len(lines), ln + 3)):
                        mark = '>>' if k + 1 == ln else '  '
                        print(f'        {mark} {k+1:>5}| {lines[k][:160]}')
            else:
                print(f'  [ok]   block#{i}  ({len(b.splitlines())} 行)')
    print(f'\n语法错误块数: {bad}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
