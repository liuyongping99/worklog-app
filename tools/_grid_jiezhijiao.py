# -*- coding: utf-8 -*-
"""接枝胶：网格线实测行边界 + 无重叠列拼接 + 单格 24x 特写
列边界沿用同款台账（LD特软三文治批次）实测垂直投影：
175/179,220,301,462,619,736,831,932,1033,1156,1257,1318
"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T08-54-28-920Z-29c1e043.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_jiezhijiao'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')

# 实测水平网格线（dark<200 全宽投影）：34/35, 54, 73, 92 -> 3 行 x 19px
BANDS = [(35, 54), (54, 73), (73, 92)]
COLS = {
    'rowno':  (170, 188),
    'code':   (195, 270),
    'name':   (276, 430),
    'spec':   (437, 586),
    'model':  (594, 703),
    'base':   (711, 798),
    'barcode': (806, 899),
    'aux':    (907, 1000),
    'stock':  (1008, 1123),
    'auxqty': (1131, 1224),
    'price':  (1232, 1286),
}


def join(tag, keys, scale, idxs=None):
    idxs = idxs or [1, 2, 3]
    y0 = BANDS[idxs[0] - 1][0]
    y1 = BANDS[idxs[-1] - 1][1]
    parts = [im.crop((COLS[k][0], y0, COLS[k][1], y1)) for k in keys]
    gap = 10
    tw = sum(p.width for p in parts) + gap * (len(parts) - 1)
    canvas = Image.new('RGB', (tw, y1 - y0), (255, 255, 255))
    x = 0
    for p in parts:
        canvas.paste(p, (x, 0))
        x += p.width + gap
    big = canvas.resize((canvas.width * scale, canvas.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, tag + '.png')
    big.save(p)
    print(tag, '->', big.size, p)


join('K_left_all_10x', ['rowno', 'code', 'name', 'spec', 'model'], 10)
join('K_qty_all_16x', ['rowno', 'code', 'spec', 'aux', 'stock', 'auxqty'], 16)
join('K_units_all_16x', ['rowno', 'code', 'model', 'base', 'barcode', 'aux'], 16)
join('K_all_6x', list(COLS.keys()), 6)

for i, (y0, y1) in enumerate(BANDS, 1):
    for label in ('code', 'name', 'spec', 'model', 'base', 'aux', 'stock', 'auxqty', 'price'):
        x0, x1 = COLS[label]
        c = im.crop((x0, y0, x1, y1))
        big = c.resize((c.width * 24, c.height * 24), Image.Resampling.LANCZOS)
        big.save(os.path.join(OUT, 'V%02d_%s_24x.png' % (i, label)))
print('CELLS DONE')

c = im.crop((160, 88, 1320, 160))
big = c.resize((c.width * 12, c.height * 12), Image.Resampling.LANCZOS)
big.save(os.path.join(OUT, 'K_bottom_12x.png'))
print('K_bottom_12x ->', big.size)
print('DONE')
