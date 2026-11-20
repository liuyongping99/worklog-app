# -*- coding: utf-8 -*-
"""杂胶续页：规格连字符 / 售价列 / 空白处 / 型号 38.5y 特写"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T11-09-02-163Z-dcc96a3b.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_zajiao2'
im = Image.open(SRC).convert('RGB')
BANDS = [(5 + 19 * i, 5 + 19 * (i + 1)) for i in range(24)]
COLS = {
    'rowno': (132, 173), 'code': (177, 253), 'name': (258, 414),
    'spec': (419, 571), 'model': (576, 688), 'base': (693, 783),
    'barcode': (788, 884), 'aux': (889, 985), 'stock': (990, 1108),
    'auxqty': (1113, 1209), 'price': (1214, 1270),
}


def join(tag, keys, scale, pages):
    idxs = [n - 37 for n in pages]
    y0, y1 = BANDS[idxs[0]][0], BANDS[idxs[-1]][1]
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


# 售价列（确认全为 **** 脱敏，无真实数字）
for a, b in [(37, 48), (49, 60)]:
    join('D_price_%02d_%02d_16x' % (a, b), ['rowno', 'code', 'stock', 'auxqty', 'price'], 16,
         list(range(a, b + 1)))

# 关键单格 30x
for n, label in [(41, 'spec'), (45, 'spec'), (56, 'spec'), (56, 'model'),
                 (60, 'spec'), (42, 'stock'), (54, 'stock'), (37, 'code'),
                 (51, 'spec'), (51, 'model')]:
    y0, y1 = BANDS[n - 37]
    x0, x1 = COLS[label]
    c = im.crop((x0, y0, x1, y1))
    big = c.resize((c.width * 30, c.height * 30), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, 'W%02d_%s_30x.png' % (n, label)))
    print('W%02d_%s_30x' % (n, label), '->', big.size)
print('DONE')
