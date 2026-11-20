# -*- coding: utf-8 -*-
"""PP板截图：无重叠逐列拼接 + 每格特写 + 树形/底部收口
实测（tools/_grid_ppban_probe.py，1317x614）：
  水平线 33,52,71,...,603 -> 30 行 x 19px（表头 y=0..33）
  垂直线 161/162/165,206/207,288,449,606,723,818,919,1020,1143,1244,1305
  -> 相比 PE板(1322x568) 整体左移 6px
"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T02-59-06-810Z-ab20fac5.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261116_ppban'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')

BANDS = [(33 + 19 * i, 33 + 19 * (i + 1)) for i in range(30)]   # 行1..行30
COLS = {
    'rowno':   (165, 206),
    'code':    (210, 286),
    'name':    (291, 447),
    'spec':    (452, 604),
    'model':   (609, 721),
    'base':    (726, 816),
    'barcode': (821, 917),
    'aux':     (922, 1018),
    'stock':   (1023, 1141),
    'auxqty':  (1146, 1242),
    'price':   (1247, 1303),
}


def join(tag, keys, scale, idxs, path=None):
    y0 = BANDS[idxs[0]][0]
    y1 = BANDS[idxs[-1]][1]
    parts = [im.crop((COLS[k][0], y0, COLS[k][1], y1)) for k in keys]
    gap = 12
    tw = sum(p.width for p in parts) + gap * (len(parts) - 1)
    canvas = Image.new('RGB', (tw, y1 - y0), (255, 255, 255))
    x = 0
    for p in parts:
        canvas.paste(p, (x, 0))
        x += p.width + gap
    big = canvas.resize((canvas.width * scale, canvas.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(path or OUT, tag + '.png'))
    print(tag, '->', big.size)


GROUPS = [(1, 9), (10, 18), (19, 27), (28, 30)]
for a, b in GROUPS:
    idxs = [n - 1 for n in range(a, b + 1)]
    tag = '%02d_%02d' % (a, b)
    join('A_left_%s_10x' % tag, ['rowno', 'code', 'name', 'spec', 'model'], 10, idxs)
    join('B_qty_%s_14x' % tag, ['rowno', 'code', 'aux', 'stock', 'auxqty'], 14, idxs)
    join('C_units_%s_14x' % tag, ['rowno', 'code', 'model', 'base', 'barcode', 'aux'], 14, idxs)

for i, (y0, y1) in enumerate(BANDS):
    n = i + 1
    for label in ('code', 'name', 'spec', 'model', 'aux', 'stock', 'auxqty'):
        x0, x1 = COLS[label]
        c = im.crop((x0, y0, x1, y1))
        big = c.resize((c.width * 24, c.height * 24), Image.Resampling.LANCZOS)
        big.save(os.path.join(OUT, 'V%02d_%s_24x.png' % (n, label)))
print('CELLS DONE')

# 紧凑的售价列全行拼接
parts = [im.crop((COLS[k][0], BANDS[0][0], COLS[k][1], BANDS[-1][1]))
         for k in ('rowno', 'code', 'price')]
gap = 12
tw = sum(p.width for p in parts) + gap * 2
canvas = Image.new('RGB', (tw, BANDS[-1][1] - BANDS[0][0]), (255, 255, 255))
x = 0
for p in parts:
    canvas.paste(p, (x, 0))
    x += p.width + gap
big = canvas.resize((canvas.width * 10, canvas.height * 10), Image.Resampling.LANCZOS)
big.save(os.path.join(OUT, 'E_price_all_10x.png'))
print('E_price_all_10x ->', big.size)

# 整页 2x
c = im.crop((0, 0, 1317, 614))
big = c.resize((c.width * 2, c.height * 2), Image.Resampling.LANCZOS)
big.save(os.path.join(OUT, 'Z_full_2x.png'))
print('Z_full_2x ->', big.size)

# 树形菜单高亮节点 / 表头 / 底部收口
for name, box, scale in [
    ('tree_6x', (0, 255, 165, 420), 6),
    ('tree_12x', (0, 280, 165, 360), 12),
    ('Z_head_8x', (160, 0, 1315, 36), 8),
    ('Z_bottom_12x', (160, 555, 900, 614), 12),
    ('Z_row31_all_12x', (160, 598, 1315, 614), 12),
    ('Z_row31_left_30x', (160, 598, 620, 614), 30),
]:
    c = im.crop(box)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name + '.png'))
    print(name, '->', big.size)
print('DONE')
