# -*- coding: utf-8 -*-
"""真实渲染 /products 模板：确认表头「序号 / 商品编号」与 10 列结构、脚本无语法错误。"""
import re
import sys

sys.path.insert(0, r'D:\WORKLOG-APP')
from app import app

with app.test_request_context('/products'):
    tpl = app.jinja_env.get_template('products.html')
    html = tpl.render(categories=[], page_title='产品管理')

m = re.search(r'<table class="product-table"[\s\S]*?<thead>([\s\S]*?)</thead>', html)
assert m, 'FAIL: 渲染结果找不到 product-table 表头'
ths = re.findall(r'<th[^>]*>(.*?)</th>', m.group(1), re.S)
ths = [re.sub(r'<[^>]+>', '', t).strip() for t in ths]
print('rendered ths =', ths)
assert len(ths) == 10, 'FAIL: 表头不是 10 列'
assert ths[0] == '序号', 'FAIL: 第 1 列不是序号'
assert ths[1] == '商品编号', 'FAIL: 第 2 列不是商品编号'
assert '编号' not in ths, 'FAIL: 旧「编号」表头残留'
assert 'renumberProductRows' in html, 'FAIL: 序号重排函数未渲染'
assert 'colspan="10"' in html, 'FAIL: 骨架屏 colspan 未同步'
print('TEMPLATE RENDER PASS')

with app.test_client() as c:
    r = c.get('/products')
    print('GET /products ->', r.status_code, '| location =', r.headers.get('Location'))
    if r.status_code == 200:
        body = r.get_data(as_text=True)
        print('  页面含「序号」=', '>序号<' in body, '| 含「商品编号」=', '>商品编号<' in body)
print('DONE')
