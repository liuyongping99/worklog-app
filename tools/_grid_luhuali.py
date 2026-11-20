# -*- coding: utf-8 -*-
"""露华里：网格线实测行边界 + 无重叠列拼接 + 单格 24x 特写
实测（tools/_grid_luhuali_probe.py）：
  水平线 35,54,73,...,339 -> 16 行 x 19px
  垂直线 161/164,205/206,287,448,605,722,817,918,1019,1142,1243,1304
"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-26-07-366Z-5be84e11.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_luhuali'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')

BANDS = [(35 + 19 * (i - 1), 35 + 19 * i) for i in range(1, 17)]
COLS = {
    'rowno':   (164, 205),
    'code':    (209, 285),
    'name':    (290, 446),
    'spec':    (451, 603),
    'model':   (608, 720),
    'base':    (725, 815),
    'barcode': (820, 916),
    'aux':     (921, 1017),
    'stock':   (1022, 1140),
    'auxqty':  (1145, 1241),
    'price':   (1246, 1302),
}


def join(tag, keys, scale, idxs):
    y0 = BANDS[idxs[0] - 1][0]
    y1 = BANDS[idxs[-1] - 1][1]
    parts = [im.crop((COLS[k][0], y0, COLS[k][1], y1)) for k in keys]
    gap = 12
    tw = sum(p.width for p in parts) + gap * (len(parts) - 1)
    canvas = Image.new('RGB', (tw, y1 - y0), (255, 255, 255))
    x = 0
    for p in parts:
        canvas.paste(p, (x, 0))
        x += p.width + gap
    big = canvas.resize((canvas.width * scale, canvas.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, tag + '.png')
    big.save(p)
    print(tag, '->', big.size)


for tag, keys, scale, idxs in [
    ('A_left_01_08_10x', ['rowno', 'code', 'name', 'spec', 'model'], 10, list(range(1, 9))),
    ('A_left_09_16_10x', ['rowno', 'code', 'name', 'spec', 'model'], 10, list(range(9, 17))),
    ('B_qty_01_08_14x', ['rowno', 'code', 'aux', 'stock', 'auxqty'], 14, list(range(1, 9))),
    ('B_qty_09_16_14x', ['rowno', 'code', 'aux', 'stock', 'auxqty'], 14, list(range(9, 17))),
    ('C_units_01_08_14x', ['rowno', 'code', 'model', 'base', 'barcode', 'aux'], 14, list(range(1, 9))),
    ('C_units_09_16_14x', ['rowno', 'code', 'model', 'base', 'barcode', 'aux'], 14, list(range(9, 17))),
    ('D_all_01_08_6x', list(COLS.keys()), 6, list(range(1, 9))),
    ('D_all_09_16_6x', list(COLS.keys()), 6, list(range(9, 17))),
]:
    join(tag, keys, scale, idxs)

for i, (y0, y1) in enumerate(BANDS, 1):
    for label in ('code', 'name', 'spec', 'model', 'base', 'aux', 'stock', 'auxqty', 'price'):
        x0, x1 = COLS[label]
        c = im.crop((x0, y0, x1, y1))
        big = c.resize((c.width * 24, c.height * 24), Image.Resampling.LANCZOS)
        big.save(os.path.join(OUT, 'V%02d_%s_24x.png' % (i, label)))
print('CELLS DONE')

c = im.crop((160, 335, 1312, 400))
big = c.resize((c.width * 10, c.height * 10), Image.Resampling.LANCZOS)
big.save(os.path.join(OUT, 'K_bottom_10x.png'))
print('K_bottom_10x ->', big.size)
print('DONE')
