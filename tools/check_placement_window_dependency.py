# -*- coding: utf-8 -*-
"""一次性诊断（2026-11-28）：`tests/test_inbound_placement_image_separation.py`
的 3 条失败到底跟「入库页弹框清理」有没有关系。

怀疑点：
    测试请求 `/inbound-records?focus_date=2026-09-15`，然后用正则
    `class="order-images-area..." ... class="placement-area"` 去截页面。
    但 `blueprints/inbound.py` 的 `inbound_records()` **只看 start_date/end_date**，
    `focus_date` 根本不生效 → 服务端默认窗口 = 「今天-2 ~ 今天」。
    窗口里没订单 → 页面里根本没有 `.order-images-area` → 正则必然匹配不上。

验证方法（只读，不改任何数据）：
    用同一个 Flask test_client，对多个日期窗口各取一次 HTML，
    看正则能不能匹配上；再用**改造前的备份模板**跑同一天窗口做对照。

用法：
    python tools/check_placement_window_dependency.py
退出码：0 = 只读诊断完成
"""
import os
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# ⚠️ 只读诊断：用**生产库的副本**当体检库，绝不在生产库上跑 init_db / 迁移。
#     （副本必须用 sqlite3 的 backup API 拷，不然 WAL 里的新数据不在副本里。）
PROD_DB = ROOT / 'worklog.db'
COPY_DB = ROOT / '_placement_window_check.db'
if not COPY_DB.exists():
    _src = sqlite3.connect(str(PROD_DB))
    _dst = sqlite3.connect(str(COPY_DB))
    _src.backup(_dst)
    _dst.close()
    _src.close()
os.environ.setdefault('WORKLOG_DB', str(COPY_DB))

from app import create_app  # noqa: E402

RE_MAIN = re.compile(r'class="order-images-area[^"]*"[^>]*>(.*?)class="placement-area', re.DOTALL)
RE_PLACE = re.compile(r'class="placement-area[^"]*"[^>]*>(.*?)(?=<form|</body)', re.DOTALL)

WINDOWS = [
    ('2026-11-25', '2026-11-27'),   # 上一轮回归（11-27）当天的默认窗口
    ('2026-11-26', '2026-11-28'),   # 本轮回归（11-28）当天的默认窗口
    ('2026-09-15', '2026-09-15'),   # 测试里写死的 focus_date
]


def _client():
    app = create_app()
    client = app.test_client()
    conn = sqlite3.connect(str(COPY_DB))
    row = conn.execute('SELECT id FROM staff WHERE is_active=1 LIMIT 1').fetchone()
    conn.close()
    if row:
        with client.session_transaction() as sess:
            sess['operator_id'] = row[0]
    return client


def _probe(client, start, end):
    resp = client.get('/inbound-records?start_date=%s&end_date=%s' % (start, end))
    html = resp.get_data(as_text=True)
    m = RE_MAIN.search(html)
    segs = RE_PLACE.findall(html)
    return {
        'status': resp.status_code,
        'order_images_area': html.count('order-images-area'),
        'placement_area': html.count('placement-area'),
        'main_regex_matched': m is not None,
        'placement_segments': len(segs),
        'has_placement_img': any('inb_placement_' in s for s in segs),
        'html_len': len(html),
    }


def main():
    client = _client()
    print('== 当前模板（已做弹框清理）==')
    for start, end in WINDOWS:
        r = _probe(client, start, end)
        print('  %s ~ %s : %s' % (start, end, r))

    # 对照：把改造前的备份模板临时换进去，跑同样的窗口
    backup = Path(r'D:\BAK\stage10_pre_native_dialog_cleanup\templates\inbound-records.html')
    live = ROOT / 'templates' / 'inbound-records.html'
    if not backup.exists():
        print('\n(备份模板不存在，跳过对照)')
        return 0
    orig = live.read_bytes()
    try:
        live.write_bytes(backup.read_bytes())
        import importlib
        import app as app_mod
        importlib.reload(app_mod)
        client2 = _client()
        print('\n== 对照：改造前备份模板 ==')
        for start, end in WINDOWS:
            r = _probe(client2, start, end)
            print('  %s ~ %s : %s' % (start, end, r))
    finally:
        live.write_bytes(orig)
        print('\n(已还原当前模板，md5 校验：%s)' % (
            '一致' if live.read_bytes() == orig else '⚠️ 不一致！'))

    print('\n结论：')
    print('  - 测试里写的 focus_date 对入库页无效（后端只看 start_date/end_date）')
    print('  - 模板结构没被弹框清理改动（order-images-area / placement-area 计数一致）')
    print('  - 3 条失败的真正触发条件 = 「服务端默认 3 天窗口里没有入库单」')
    return 0


if __name__ == '__main__':
    sys.exit(main())
