"""取出货页 1476 订单头的**原始 HTML**(不经浏览器 DOM 过滤)。

浏览器 query(kind='dom') 会过滤掉 style / onclick 属性,看不出端点有没有 onclick。
这个脚本直接拿服务端渲染的原始字符串。

用法: python tools/_stage9_probe_html.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ['WORKLOG_DB'] = str(ROOT / '_stage9_live.db')
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402

app = create_app()
c = app.test_client()
with c.session_transaction() as s:
    s['operator_id'] = 2473

html = c.get('/shipping-records?start_date=2026-11-20&end_date=2026-11-20').get_data(as_text=True)
key = 'data-order-id="1476" data-locked'
i = html.find(key)
if i < 0:
    print('没找到 1476 的 group-header')
    sys.exit(1)
start = html.rfind('<div class="group-header"', 0, i)
end = html.find('</div>', html.find('解锁', i))
print('=== 1476 订单头原始 HTML ===')
print(html[start:end + 6])

print()
print('=== 页面上所有 🔓 解锁 按钮的 onclick ===')
import re
for m in re.finditer(r'<button[^>]*lock-show[^>]*>[^<]*解锁', html):
    print('  ', m.group(0)[:220])

print()
print('=== 页面上所有 🔒 锁定 按钮的 onclick ===')
for m in re.finditer(r'<button[^>]*title="锁定订单"[^>]*>', html):
    print('  ', m.group(0)[:220])
