# -*- coding: utf-8 -*-
"""PE板截图：行4-15 数量列二次拼接 + 行12 辅助单位墨迹投影"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T02-14-15-813Z-d393b625.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261116_peiban'
im = Image.open(SRC).convert('RGB')

BANDS = [(34 + 19 * i, 34 + 19 * (i + 1)) for i in range(25)]
COLS = {
    'rowno':   (171, 212),
    'code':    (216, 292),
    'aux':     (928, 1024),
    'stock':   (1029, 1147),
    'auxqty':  (1152, 1248),
}


def join(tag, keys, scale, first, last):
    y0 = BANDS[first - 1][0]
    y1 = BANDS[last - 1][1]
    parts = [im.crop((COLS[k][0], y0, COLS[k][1], y1)) for k in keys]
    gap = 14
    tw = sum(p.width for p in parts) + gap * (len(parts) - 1)
    cv = Image.new('RGB', (tw, y1 - y0), (255, 255, 255))
    x = 0
    for p in parts:
        cv.paste(p, (x, 0))
        x += p.width + gap
    big = cv.resize((cv.width * scale, cv.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, tag + '.png'))
    print(tag, '->', big.size)


join('F_qty_04_09_20x', ['rowno', 'code', 'stock', 'auxqty'], 20, 4, 9)
join('F_qty_10_15_20x', ['rowno', 'code', 'stock', 'auxqty'], 20, 10, 15)

# 行12 辅助单位单格 40x（含左右各 4px 边界，看是否被切断）
c = im.crop((922, BANDS[11][0], 1030, BANDS[11][1]))
big = c.resize((c.width * 40, c.height * 40), Image.Resampling.LANCZOS)
big.save(os.path.join(OUT, 'W12_aux_cell_40x.png'))
print('W12_aux_cell_40x ->', big.size)

# 墨迹投影：辅助单位列内深蓝色文字的 x 分布
px = im.load()
y0, y1 = BANDS[11]
cols = []
for x in range(922, 1032):
    n = 0
    for y in range(y0, y1):
        r, g, b = px[x, y]
        if b > r + 25 and b > g + 20 and r < 150:   # 深蓝墨迹
            n += 1
    cols.append((x, n))
ink = [x for x, n in cols if n > 0]
print('ROW12 aux ink x-range =', (min(ink), max(ink)) if ink else None)
clusters = []
s = None
for x, n in cols:
    if n > 0 and s is None:
        s = x
    elif n == 0 and s is not None:
        clusters.append((s, x - 1))
        s = None
if s is not None:
    clusters.append((s, cols[-1][0]))
print('ROW12 aux ink clusters =', clusters)
print('  列边界：aux 925..1026，stock 1029..1147')
print('  最后墨迹到 aux 右边界距离 =', 1026 - max(ink) if ink else None)
print('DONE')
