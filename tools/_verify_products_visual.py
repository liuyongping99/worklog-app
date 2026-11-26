# -*- coding: utf-8 -*-
"""/products 可读性改造的一站式验证。

用法: python -X utf8 tools/_verify_products_visual.py
产出:
  - 模板渲染 / JS 语法 / jsdom 交互回归结果（控制台）
  - %TEMP%/products_fs_*.png 五张 Edge 无头截图（标准 / 大字 / 特大 / 弹窗 / 窄屏）
fixture 全部来自本机 Flask 真实接口，不构造假数据。
"""
import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = r'D:\WORKLOG-APP'
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from app import app                      # noqa: E402
from models import ProductCategory      # noqa: E402

PY = sys.executable
EDGE = r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
TMP = tempfile.gettempdir()
TPL = 'templates/products.html'


def normalize_crlf():
    raw = open(TPL, 'rb').read().decode('utf-8')
    fixed = raw.replace('\r\n', '\n').replace('\n', '\r\n')
    if fixed != raw:
        open(TPL, 'wb').write(fixed.encode('utf-8'))
    print('[file] CRLF = %d | bare LF = %d | bytes = %d' % (
        fixed.count('\r\n'), fixed.count('\n') - fixed.count('\r\n'),
        len(fixed.encode('utf-8'))))
    return fixed.replace('\r\n', '\n')


def check_scale_vars(text):
    css = text[text.index('<style>'):text.index('</style>')]
    keys = set(re.findall(r'--pg-fs-([0-9_]+)', css))
    large = css[css.index(':root[data-fs="large"] {'):css.index(':root[data-fs="xlarge"] {')]
    xlarge = css[css.index(':root[data-fs="xlarge"] {'):]
    miss_l = [k for k in keys if '--pg-fs-%s:' % k not in large]
    miss_x = [k for k in keys if '--pg-fs-%s:' % k not in xlarge]
    print('[css] font-size vars = %d | missing large = %s | missing xlarge = %s'
          % (len(keys), miss_l, miss_x))
    assert not miss_l and not miss_x, 'FAIL: 字号档位缺变量'
    assert 'font-size: var(--pg-fs-' in css, 'FAIL: 字号未变量化'


def build_fixture():
    with app.test_request_context('/products'):
        roots = ProductCategory.get_children(None)
        tree = []
        for r in roots:
            children = [dict(c) for c in ProductCategory.get_children(r['id'])]
            node = dict(r)
            node['children'] = children
            node['has_children'] = len(children) > 0
            for c in children:
                c['has_children'] = len(ProductCategory.get_children(c['id'])) > 0
                c['children'] = []
            tree.append(node)
        html = app.jinja_env.get_template('products.html').render(
            categories=tree, page_title='产品管理')

    with app.test_client() as c:
        all_data = c.get('/api/v1/products').get_json()
        cats = {str(i): c.get('/api/v1/products?category_id=%d' % i).get_json()
                for i in (2, 9, 26)}
        children = {str(i): c.get('/api/v1/product-categories/%d/children' % i).get_json()
                    for i in (2, 9)}
    fixture = {'all': all_data, 'cats': cats, 'children': children}
    print('[fixture] all=%d cats=%s children=%s' % (
        len(all_data['products']),
        {k: len(v['products']) for k, v in cats.items()},
        {k: len(v.get('children', [])) for k, v in children.items()}))
    return html, fixture


def check_js_syntax(html):
    scripts = re.findall(r'<script>(.*?)</script>', html, re.S)
    print('[js] inline script blocks =', len(scripts))
    assert len(scripts) >= 2, 'FAIL: 缺少提前设置档位的 script'
    for i, js in enumerate(scripts):
        fp = os.path.join(TMP, 'products_inline_%d.js' % i)
        with open(fp, 'w', encoding='utf-8') as f:
            f.write(js)
        r = subprocess.run(['node', '--check', fp], capture_output=True,
                           text=True, encoding='utf-8')
        print('[js] block %d chars=%d exit=%d %s' % (
            i, len(js), r.returncode, (r.stderr or '').strip()[:160]))
        assert r.returncode == 0, 'FAIL: JS 语法错误'
        os.remove(fp)


def run_jsdom(html, fixture):
    hp = os.path.join(TMP, 'products_ui.html')
    dp = os.path.join(TMP, 'products_ui.json')
    with open(hp, 'w', encoding='utf-8') as f:
        f.write(html)
    with open(dp, 'w', encoding='utf-8') as f:
        json.dump(fixture, f, ensure_ascii=False)
    r1 = subprocess.run([PY, '-X', 'utf8', 'tools/_verify_products_render.py'],
                        capture_output=True, text=True, encoding='utf-8')
    print('[render] exit=%d | %s' % (
        r1.returncode, ' / '.join(r1.stdout.strip().splitlines()[:2])))
    print('[render] errors:', (r1.stderr or '').strip()[-200:])
    assert r1.returncode == 0, 'FAIL: 模板渲染验证未通过'
    r2 = subprocess.run(['node', 'tools/_verify_products_ui.js', hp, dp],
                        capture_output=True, text=True, encoding='utf-8')
    tail = r2.stdout.strip().splitlines()[-1] if r2.stdout.strip() else ''
    print('[jsdom] exit=%d | %s' % (r2.returncode, tail))
    if r2.stderr.strip():
        print('[jsdom] stderr:', r2.stderr.strip()[-300:])
    assert r2.returncode == 0, 'FAIL: jsdom 行为验证未通过'
    os.remove(hp)
    os.remove(dp)


def make_preview(html, fixture):
    """把外链 CSS/JS 内联，并伪装 fetch，使 file:// 下可离线渲染。"""
    css = open('static/css/app.css', encoding='utf-8').read()
    common = open('static/js/common.js', encoding='utf-8').read()
    m = re.search(r'<link[^>]*css/app[.]css[^>]*>', html)
    if m:
        html = html.replace(m.group(0), '<style>' + css + '</style>', 1)
    m = re.search(r'<script[^>]*js/common[.]js[^>]*></script>', html)
    if m:
        html = html.replace(m.group(0), '<script>' + common + '</script>', 1)

    mock = """<script>
window.__fx = %s;
window.fetch = function(url) {
  var d = window.__fx, p;
  if (url === '/api/v1/products') p = d.all;
  else if (url.indexOf('/api/v1/products?category_id=') === 0) {
    var id = decodeURIComponent(url.split('category_id=')[1]);
    p = d.cats[id] || {success:true, products:[], warehouse:d.all.warehouse};
  } else if (url.indexOf('/api/v1/product-categories/') === 0) {
    var m = url.split('/api/v1/product-categories/')[1].split('/')[0];
    p = d.children[m] || {success:true, children:[]};
  } else p = {success:false};
  return Promise.resolve({ok:true, json:function(){return Promise.resolve(p);}});
};
</script>""" % json.dumps(fixture, ensure_ascii=False).replace('<', '\\u003c')
    return html.replace('</head>', mock + '</head>')


def screenshot(base_html, name, size, extra_script=''):
    hp = os.path.join(TMP, 'products_preview_%s.html' % name)
    png = os.path.join(TMP, 'products_fs_%s.png' % name)
    html = base_html
    if extra_script:
        html = html.replace('</body>', '<script>' + extra_script + '</script></body>')
    with open(hp, 'w', encoding='utf-8') as f:
        f.write(html)
    if not os.path.exists(EDGE):
        print('[shot] Edge 未找到，跳过截图')
        return
    args = [EDGE, '--headless=new', '--disable-gpu', '--no-sandbox',
            '--hide-scrollbars',
            '--user-data-dir=' + os.path.join(TMP, 'edge_products_fs_' + name),
            '--window-size=' + size, '--virtual-time-budget=2800',
            '--screenshot=' + png, 'file:///' + hp.replace('\\', '/')]
    r = subprocess.run(args, capture_output=True, text=True,
                       encoding='utf-8', timeout=90)
    print('[shot] %-22s exit=%d bytes=%s' % (
        name, r.returncode, os.path.getsize(png) if os.path.exists(png) else 'MISSING'))


def main():
    text = normalize_crlf()
    check_scale_vars(text)
    html, fixture = build_fixture()
    check_js_syntax(html)
    run_jsdom(html, fixture)
    base = make_preview(html, fixture)
    screenshot(base, 'standard', '1440,1000', "setProductsFontScale('standard');")
    screenshot(base, 'large', '1440,1000')
    screenshot(base, 'xlarge', '1440,1000', "setProductsFontScale('xlarge');")
    screenshot(base, 'modal', '1440,1000',
               "setTimeout(function(){var n=document.querySelector('#categoryTree .node[data-level=\"2\"]');"
               "if(n)n.click();setTimeout(function(){openProductModal();},250);},200);")
    screenshot(base, 'narrow', '480,1700')
    print('\nALL VERIFY PASS')


if __name__ == '__main__':
    main()
