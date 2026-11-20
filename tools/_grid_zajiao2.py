# -*- coding: utf-8 -*-
"""杂胶续页(行37-60)：无重叠逐列拼接 + 每格特写
实测（tools/_grid_zajiao2_probe.py）：
  水平线 5,24,43,...,461 -> 24 行 x 19px（行37..行60）
  垂直线 128/129/132,173/174,255,416,573,690,785,886,987,1110,1211,1272
  -> 相比上一张截图(1327x735)整体左移 26px
"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T11-09-02-163Z-dcc96a3b.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_zajiao2'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')

BANDS = [(5 + 19 * i, 5 + 19 * (i + 1)) for i in range(24)]   # 行37..行60
COLS = {
    'rowno':   (132, 173),
    'code':    (177, 253),
    'name':    (258, 414),
    'spec':    (419, 571),
    'model':   (576, 688),
    'base':    (693, 783),
    'barcode': (788, 884),
    'aux':     (889, 985),
    'stock':   (990, 1108),
    'auxqty':  (1113, 1209),
    'price':   (1214, 1270),
}


def page_row(i):
    """i: 0..23 -> 截图中的行号 37..60"""
    return 37 + i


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


GROUPS = [(37, 44), (45, 52), (53, 60)]
for a, b in GROUPS:
    idxs = [n - 37 for n in range(a, b + 1)]
    tag = '%02d_%02d' % (a, b)
    join('A_left_%s_10x' % tag, ['rowno', 'code', 'name', 'spec', 'model'], 10, idxs)
    join('B_qty_%s_14x' % tag, ['rowno', 'code', 'aux', 'stock', 'auxqty'], 14, idxs)
    join('C_units_%s_14x' % tag, ['rowno', 'code', 'model', 'base', 'barcode', 'aux'], 14, idxs)

for i, (y0, y1) in enumerate(BANDS):
    n = page_row(i)
    for label in ('code', 'spec', 'model', 'aux', 'stock', 'auxqty'):
        x0, x1 = COLS[label]
        c = im.crop((x0, y0, x1, y1))
        big = c.resize((c.width * 24, c.height * 24), Image.Resampling.LANCZOS)
        big.save(os.path.join(OUT, 'V%02d_%s_24x.png' % (n, label)))
print('CELLS DONE')

# 整页 2x（便于人工确认起止行与树形菜单）
c = im.crop((0, 0, 1292, 465))
big = c.resize((c.width * 2, c.height * 2), Image.Resampling.LANCZOS)
big.save(os.path.join(OUT, 'Z_full_2x.png'))
print('Z_full_2x ->', big.size)

# 顶部/底部收口
for name, box, scale in [
    ('Z_top_12x', (120, 0, 700, 30), 12),
    ('Z_bottom_12x', (120, 440, 700, 465), 12),
    ('Z_bottom_20x', (120, 442, 500, 465), 20),
]:
    c = im.crop(box)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name + '.png'))
    print(name, '->', big.size)
print('DONE')
