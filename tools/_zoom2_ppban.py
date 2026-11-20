# -*- coding: utf-8 -*-
"""PP板：型号字符串客观比对 + 关键单格 30x 特写"""
from PIL import Image, ImageDraw, ImageFont
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T02-59-06-810Z-ab20fac5.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261116_ppban'
im = Image.open(SRC).convert('RGB')
BANDS = [(33 + 19 * i, 33 + 19 * (i + 1)) for i in range(30)]
COLS = {'rowno': (165, 206), 'code': (210, 286), 'name': (291, 447),
        'spec': (452, 604), 'model': (609, 721), 'base': (726, 816),
        'barcode': (821, 917), 'aux': (922, 1018), 'stock': (1023, 1141),
        'auxqty': (1146, 1242), 'price': (1247, 1303)}


def clusters(img, thr=150):
    px = img.load()
    w, h = img.size
    cols = [sum(1 for y in range(h) if all(v < thr for v in px[x, y][:3])) for x in range(w)]
    out, s = [], None
    for i, n in enumerate(cols):
        if n > 0 and s is None:
            s = i
        elif n == 0 and s is not None:
            out.append((s, i - 1)); s = None
    if s is not None:
        out.append((s, w - 1))
    return out


y0, y1 = BANDS[0]
real = clusters(im.crop((COLS['model'][0], y0, COLS['model'][1], y1)))
print('REAL row01 model clusters(%d): %s' % (len(real), real))
print()
for size in (12, 13):
    for tag, s in [('A_mi_star_mi', '0.914米*1.2米'),
                   ('B_star_mi', '0.914*1.2米'),
                   ('C_mi_x_mi', '0.914米×1.2米'),
                   ('D_mi_x', '0.914×1.2米')]:
        f = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', size)
        img = Image.new('RGB', (220, 30), 'white')
        ImageDraw.Draw(img).text((0, -1), s, fill=(0, 0, 0), font=f)
        c = clusters(img)
        # 对齐评分：簇数差 + 各簇起点/宽度差
        n = min(len(c), len(real))
        err = 100 * abs(len(c) - len(real)) + sum(
            abs(c[i][0] - real[i][0]) + abs((c[i][1] - c[i][0]) - (real[i][1] - real[i][0]))
            for i in range(n))
        print('size=%d %-14s err=%4d clusters(%d): %s' % (size, tag, err, len(c), c[:14]))

# 关键单格 30x
TARGETS = [
    (18, 'model'), (23, 'spec'), (21, 'spec'), (22, 'spec'), (6, 'stock'),
    (6, 'auxqty'), (17, 'aux'), (18, 'aux'), (19, 'auxqty'), (20, 'auxqty'),
    (24, 'base'), (24, 'aux'), (25, 'code'), (26, 'code'),
    (28, 'code'), (29, 'code'), (1, 'spec'), (24, 'spec'),
]
for rowno, key in TARGETS:
    y0, y1 = BANDS[rowno - 1]
    x0, x1 = COLS[key]
    c = im.crop((x0, y0, x1, y1))
    big = c.resize((c.width * 30, c.height * 30), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, 'W%02d_%s_30x.png' % (rowno, key))
    big.save(p)
print('SPECIALS DONE', len(TARGETS))
