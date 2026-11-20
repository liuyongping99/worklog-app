# -*- coding: utf-8 -*-
"""弹力胶1.4：列边界精确化 + 关键歧义高倍特写 + 无重叠拼接图"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T06-29-59-839Z-4cae0211.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_tanlijiao14'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
W, H = im.size

# 行坐标：实测横线 32,52,71,...,717（36 行，行高 19）
def rowbox(n, pad=0):
    return (32 + (n - 1) * 19 - pad, 32 + n * 19 + pad)


def crop(name, box, scale):
    x = im.crop(box)
    b = x.resize((x.width * scale, x.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    b.save(p)
    print(name, box, '->', b.size)


# --- 检测横线（行边界） ---
pix = im.load()
lines = []
for y in range(20, H):
    dark = sum(1 for x in range(160, 1180, 4) if sum(pix[x, y]) < 600)
    if dark > 200:
        lines.append(y)
# 合并相邻
merged = []
for y in lines:
    if merged and y - merged[-1][-1] <= 2:
        merged[-1].append(y)
    else:
        merged.append([y])
print('HORIZONTAL LINES:', [sum(g) // len(g) for g in merged][:50])

# --- 单列特写 ---
COLS = {
    'rowno': (155, 195),
    'code': (193, 295),
    'name': (293, 425),
    'spec': (420, 570),
    'model': (565, 710),
    'baseunit': (700, 782),
    'auxunit': (855, 950),
    'stock': (945, 1018),
    'auxqty': (1012, 1112),
}
for tag, segs in [('s1', (1, 12)), ('s2', (13, 24)), ('s3', (25, 36))]:
    a, b = segs
    y0, y1 = rowbox(a, 1)[0], rowbox(b, 1)[1]
    for col, (xa, xb) in COLS.items():
        crop('%s_%s_%02d_%02d_12x' % (col, tag, a, b), (xa, y0, xb, y1), 12)

# --- 编号列 24x（确认 02060137/34 等） ---
for tag, segs in [('c1', (1, 12)), ('c2', (13, 24)), ('c3', (25, 36))]:
    a, b = segs
    crop('code_%s_24x' % tag, (193, rowbox(a, 1)[0], 295, rowbox(b, 1)[1]), 24)

# --- 无重叠拼接：行号|编号|规格|辅助单位|库存|辅助数量 ---
JOIN = [(155, 195), (193, 295), (420, 570), (855, 950), (945, 1018), (1012, 1112)]


def join(name, a, b, scale):
    y0, y1 = rowbox(a, 1)[0], rowbox(b, 1)[1]
    parts = [im.crop((xa, y0, xb, y1)) for xa, xb in JOIN]
    gap = 6
    total = sum(p.width for p in parts) + gap * (len(parts) - 1)
    out = Image.new('RGB', (total, y1 - y0), (255, 255, 255))
    x = 0
    for p in parts:
        out.paste(p, (x, 0))
        x += p.width + gap
    big = out.resize((out.width * scale, out.height * scale), Image.Resampling.LANCZOS)
    path = os.path.join(OUT, name + '.png')
    big.save(path)
    print(name, (a, b), '->', big.size)


for tag, segs in [('j1', (1, 9)), ('j2', (10, 18)), ('j3', (19, 27)), ('j4', (28, 36))]:
    join('join_%s_%02d_%02d_6x' % (tag, segs[0], segs[1]), segs[0], segs[1], 6)

# --- 关键单行 24x ---
for n in (14, 15, 21, 28, 29, 30, 31, 33, 34, 35, 36):
    y0, y1 = rowbox(n, 1)
    crop('row%02d_left_20x' % n, (155, y0, 710, y1), 20)

# 底部边缘
crop('bottom_16x', (155, 690, 1180, H), 16)
print('DONE')
