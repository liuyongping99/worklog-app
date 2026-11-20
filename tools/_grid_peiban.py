# -*- coding: utf-8 -*-
"""PE板截图：无重叠逐列拼接 + 每格特写 + 树形/底部收口
实测（tools/_grid_peiban_probe.py，1322x568）：
  水平线 34,53,72,...,509 -> 25 行 x 19px（表头 y=0..34）
  垂直线 167/168/171,212/213,294,455,612,729,824,925,1026,1149,1250,1311
  -> 相比杂胶续页(1292x465)整体右移 39px
"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T02-14-15-813Z-d393b625.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261116_peiban'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')

BANDS = [(34 + 19 * i, 34 + 19 * (i + 1)) for i in range(25)]   # 行1..行25
COLS = {
    'rowno':   (171, 212),
    'code':    (216, 292),
    'name':    (297, 453),
    'spec':    (458, 610),
    'model':   (615, 727),
    'base':    (732, 822),
    'barcode': (827, 923),
    'aux':     (928, 1024),
    'stock':   (1029, 1147),
    'auxqty':  (1152, 1248),
    'price':   (1253, 1309),
}


def join(tag, keys, scale, idxs):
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
    big.save(os.path.join(OUT, tag + '.png'))
    print(tag, '->', big.size)


GROUPS = [(1, 9), (10, 18), (19, 25)]
for a, b in GROUPS:
    idxs = [n - 1 for n in range(a, b + 1)]
    tag = '%02d_%02d' % (a, b)
    join('A_left_%s_10x' % tag, ['rowno', 'code', 'name', 'spec', 'model'], 10, idxs)
    join('B_qty_%s_14x' % tag, ['rowno', 'code', 'aux', 'stock', 'auxqty'], 14, idxs)
    join('C_units_%s_14x' % tag, ['rowno', 'code', 'model', 'base', 'barcode', 'aux'], 14, idxs)

for i, (y0, y1) in enumerate(BANDS):
    n = i + 1
    for label in ('code', 'spec', 'model', 'aux', 'stock', 'auxqty'):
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

# 整页 2x（树形菜单 + 表头 + 起止行）
c = im.crop((0, 0, 1322, 520))
big = c.resize((c.width * 2, c.height * 2), Image.Resampling.LANCZOS)
big.save(os.path.join(OUT, 'Z_full_2x.png'))
print('Z_full_2x ->', big.size)

# 树形菜单高亮节点
for name, box, scale in [
    ('tree_6x', (0, 250, 165, 420), 6),
    ('tree_12x', (0, 290, 165, 370), 12),
]:
    c = im.crop(box)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name + '.png'))
    print(name, '->', big.size)

# 顶部表头 / 底部收口
for name, box, scale in [
    ('Z_head_8x', (160, 0, 1320, 36), 8),
    ('Z_bottom_12x', (160, 490, 900, 568), 12),
    ('Z_bottom_20x', (160, 500, 600, 568), 20),
    ('Z_row26_all_12x', (160, 505, 1320, 560), 12),
]:
    c = im.crop(box)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name + '.png'))
    print(name, '->', big.size)
print('DONE')
