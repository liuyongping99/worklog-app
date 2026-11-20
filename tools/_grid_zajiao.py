# -*- coding: utf-8 -*-
"""杂胶：网格线实测行边界 + 无重叠列拼接 + 底部收口 + 单格特写
实测（tools/_grid_zajiao_probe.py）：
  水平线 34,53,72,...,718 -> 36 行 x 19px；y=730 还有一条线需确认是否第 37 行
  垂直线 154/155/158,199/200,281,442,599,716,811,912,1013,1136,1237,1298
"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-46-43-735Z-8db4352a.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_zajiao'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')

BANDS = [(34 + 19 * (i - 1), 34 + 19 * i) for i in range(1, 37)]
COLS = {
    'rowno':   (158, 199),
    'code':    (203, 279),
    'name':    (284, 440),
    'spec':    (445, 597),
    'model':   (602, 714),
    'base':    (719, 809),
    'barcode': (814, 910),
    'aux':     (915, 1011),
    'stock':   (1016, 1134),
    'auxqty':  (1139, 1235),
    'price':   (1240, 1296),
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
    big.save(os.path.join(OUT, tag + '.png'))
    print(tag, '->', big.size)


GROUPS = [(1, 9), (10, 18), (19, 27), (28, 36)]
for a, b in GROUPS:
    idxs = list(range(a, b + 1))
    tag = '%02d_%02d' % (a, b)
    join('A_left_%s_10x' % tag, ['rowno', 'code', 'name', 'spec', 'model'], 10, idxs)
    join('B_qty_%s_14x' % tag, ['rowno', 'code', 'aux', 'stock', 'auxqty'], 14, idxs)
    join('C_units_%s_14x' % tag, ['rowno', 'code', 'model', 'base', 'barcode', 'aux'], 14, idxs)

for i, (y0, y1) in enumerate(BANDS, 1):
    for label in ('code', 'spec', 'model', 'aux', 'stock', 'auxqty'):
        x0, x1 = COLS[label]
        c = im.crop((x0, y0, x1, y1))
        big = c.resize((c.width * 24, c.height * 24), Image.Resampling.LANCZOS)
        big.save(os.path.join(OUT, 'V%02d_%s_24x.png' % (i, label)))
print('CELLS DONE')

for name, box, scale in [
    ('Z_bottom_12x', (150, 710, 1310, 735), 12),
    ('Z_bottom_20x', (150, 715, 700, 735), 20),
    ('Z_full_2x', (0, 0, 1327, 735), 2),
]:
    c = im.crop(box)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name + '.png'))
    print(name, '->', big.size)
print('DONE')
