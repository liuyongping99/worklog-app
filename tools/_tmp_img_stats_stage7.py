# -*- coding: utf-8 -*-
"""阶段 7 收尾核对 · 一次性脚本（只读）：三大订单图片 source 分布 + 摆放图统计。

用途：刷新 CLAUDE.md「订单三表结构」「摆放图标记表」两节里的活库快照数字。
跑法：cd D:\\worklog-app && python tools\\_tmp_img_stats_stage7.py

⚠️ 按 CLAUDE.md「商品档案批量维护 SOP」F 节：一次性脚本留在 tools/ 作审计凭证，不删除。
"""
import sqlite3
import time

DB = r'D:\worklog-app\worklog.db'

conn = sqlite3.connect('file:' + DB + '?mode=ro', uri=True)
cur = conn.cursor()

for tbl in ('shipping_images', 'inbound_images', 'loading_order_images'):
    print('\n== %s ==' % tbl)
    try:
        for src, n in cur.execute(
                'SELECT source, COUNT(*) FROM %s GROUP BY source ORDER BY 2 DESC' % tbl):
            print('   %-20s %s' % (src, n))
    except Exception as exc:
        print('   ERR', exc)

print('\n== 摆放图标记 ==')
for marks, imgs, tbl in (
        ('placement_marks', 'shipping_images', 'shipping'),
        ('inbound_placement_marks', 'inbound_images', 'inbound'),
        ('loading_placement_marks', 'loading_order_images', 'loading')):
    try:
        n = cur.execute('SELECT COUNT(*) FROM %s' % marks).fetchone()[0]
        img = cur.execute(
            "SELECT COUNT(*) FROM %s WHERE source='placement'" % imgs).fetchone()[0]
        cov = cur.execute(
            'SELECT COUNT(DISTINCT image_id) FROM %s' % marks).fetchone()[0]
        print('   %-26s 标记 %-6s 覆盖 %-5s 张图 / 同库摆放图 %s 张'
              % (marks, n, cov, img))
    except Exception as exc:
        print('   %-26s ERR %s' % (marks, exc))

print('\n== 库存 7 表 ==')
for t in ('warehouses', 'product_stock', 'stock_ledger', 'stock_postings',
          'stock_posting_skips', 'stock_counts', 'stock_count_items'):
    print('   %-22s %s' % (t, cur.execute('SELECT COUNT(*) FROM %s' % t).fetchone()[0]))

conn.close()
print('\nnow', time.strftime('%Y-%m-%d %H:%M:%S'))
