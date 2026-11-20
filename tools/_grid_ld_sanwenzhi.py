# -*- coding: utf-8 -*-
"""LD特软三文治：按实测行带 (35,54,73,92,111,130,149) 生成无重叠拼接图"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T07-50-38-370Z-df876215.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_ld_sanwenzhi'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')

# 实测水平网格线（dark<235, 全宽投影）：表头底 35，之后每 19px 一条到底边 149
BANDS = [(35, 54), (54, 73), (73, 92), (92, 111), (111, 130), (130, 149)]

# 实测列边界（vertical projection）：175/179,220,301,462,619,736,831,932,1033,1156,1257,1318
COLS = {
    'rowno':  (182, 216),
    'code':   (224, 298),
    'name':   (305, 458),
    'spec':   (466, 615),
    'model':  (623, 732),
    'base':   (740, 828),
    'barcode': (835, 928),
    'aux':    (936, 1030),
    'stock':  (1037, 1152),
    'auxqty': (1160, 1253),
    'price':  (1261, 1316),
}


def join(tag, keys, scale, idxs=None):
    idxs = idxs or list(range(1, 7))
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
    big = canvas.resize((canvas.width * scale, canvas.height * scale),
                        Image.Resampling.LANCZOS)
    p = os.path.join(OUT, tag + '.png')
    big.save(p)
    print(tag, keys, (y0, y1), '->', big.size, p)


join('K_left_all_10x', ['rowno', 'code', 'name', 'spec', 'model'], 10)
join('K_qty_all_10x', ['rowno', 'code', 'spec', 'aux', 'stock', 'auxqty'], 10)
join('K_units_all_10x', ['rowno', 'code', 'model', 'base', 'barcode', 'aux'], 10)
join('K_all_6x', list(COLS.keys()), 6)
join('K_qty_1_3_16x', ['rowno', 'code', 'spec', 'aux', 'stock', 'auxqty'], 16, [1, 2, 3])
join('K_qty_4_6_16x', ['rowno', 'code', 'spec', 'aux', 'stock', 'auxqty'], 16, [4, 5, 6])

# 每格 24x 单格特写
for i, (y0, y1) in enumerate(BANDS, 1):
    for label in ('code', 'name', 'spec', 'model', 'base', 'aux', 'stock', 'auxqty', 'price'):
        x0, x1 = COLS[label]
        c = im.crop((x0, y0, x1, y1))
        big = c.resize((c.width * 24, c.height * 24), Image.Resampling.LANCZOS)
        big.save(os.path.join(OUT, 'R%02d_%s_24x.png' % (i, label)))
print('CELLS DONE')

# 底边（第6行下方是否还有数据）
c = im.crop((160, 145, 1325, 215))
big = c.resize((c.width * 10, c.height * 10), Image.Resampling.LANCZOS)
big.save(os.path.join(OUT, 'K_bottom_10x.png'))
print('K_bottom_10x', big.size)
print('DONE')
