# -*- coding: utf-8 -*-
"""阶段 9 渲染冒烟：出货页 / 装柜页 / 库存页能否正常渲染 + 关键元素在不在。

只读渲染，不写库。
"""
import os
import re
import sys
import tempfile
import shutil

ROOT = r'D:\worklog-app'
sys.path.insert(0, ROOT)

# 用临时库,别碰生产
tmp = tempfile.mkdtemp(prefix='stage9_render_')
os.environ['WORKLOG_DB'] = os.path.join(tmp, 'render.db')
shutil.copy2(os.path.join(ROOT, 'worklog.db'), os.environ['WORKLOG_DB'])

import importlib
for name in list(sys.modules):
    if name == 'models._db' or name.startswith('models.'):
        del sys.modules[name]
import models._db  # noqa
importlib.reload(models._db)

from app import create_app  # noqa

app = create_app()
app.config['TESTING'] = True
client = app.test_client()

# 登录(与 tests/test_stock_posting_ui.py 同款:直接挂 session)
import sqlite3  # noqa
_conn = sqlite3.connect(os.environ['WORKLOG_DB'])
_conn.row_factory = sqlite3.Row
try:
    row = _conn.execute(
        "SELECT id FROM staff WHERE is_active = 1 ORDER BY id LIMIT 1").fetchone()
    if row is None:
        _conn.execute(
            "INSERT INTO staff (name, role, is_active, created_at) "
            "VALUES ('阶段9渲染检查', '文员', 1, datetime('now','localtime'))")
        _conn.commit()
        sid = int(_conn.execute('SELECT last_insert_rowid()').fetchone()[0])
    else:
        sid = int(row['id'])
finally:
    _conn.close()
with client.session_transaction() as sess:
    sess['operator_id'] = sid
print('登录操作员 sid =', sid)

checks = [
    # ⚠️ 装柜单只有 26 张,全在 2026-05~10 月 → 必须带日期范围才渲染得到订单头
    ('/shipping-records', ['📤 扣减', '↩ 冲销', 'stock-badge-area', 'stock-post-btn',
                            'openStockPostModal', "apiBase: '/api/v1/shipping-orders'"]),
    ('/loading-orders?start_date=2026-05-01&end_date=2026-10-31',
     ['📤 扣减', '↩ 冲销', 'stock-badge-area', 'stock-post-btn',
      'openStockPostModal', "apiBase: '/api/v1/loading-orders'"]),
    ('/stock', ['qty.neg', 'class="num qty']),
    ('/stock-zero', ['qty.neg']),
]

fail = 0
for url, needles in checks:
    try:
        r = client.get(url, follow_redirects=True)
        html = r.get_data(as_text=True)
        ok = r.status_code == 200
        print(f'\n=== {url} → HTTP {r.status_code}  len={len(html)}')
        if not ok:
            fail += 1
            continue
        for n in needles:
            hit = n in html
            print(f'   {"OK  " if hit else "MISS"} {n}')
            if not hit:
                fail += 1
    except Exception as e:
        print(f'\n=== {url} → EXCEPTION {type(e).__name__}: {e}')
        fail += 1

# 弹框自己的 script 块里不能有原生 alert(
# ⚠️ 只查弹框那一段(从 openStockPostModal 到文件尾),别把页面其它脚本算进来
for url in ('/shipping-records', '/loading-orders?start_date=2026-05-01&end_date=2026-10-31'):
    html = client.get(url, follow_redirects=True).get_data(as_text=True)
    i = html.find('function openStockPostModal')
    seg = html[i:] if i >= 0 else ''
    # 弹框 script 以 </script> 结束
    j = seg.find('</script>')
    seg = seg[:j] if j > 0 else seg
    if 'alert(' in seg:
        print(f'\n❌ {url} 的扣减弹框里出现了原生 alert(')
        fail += 1
    else:
        print(f'\n✅ {url} 的扣减弹框无原生 alert(')

shutil.rmtree(tmp, ignore_errors=True)
print(f'\n==== 失败项 = {fail} ====')
sys.exit(1 if fail else 0)
