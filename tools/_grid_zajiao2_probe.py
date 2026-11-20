# -*- coding: utf-8 -*-
"""杂胶续页(行37-60)截图：网格线投影实测（水平 / 垂直）"""
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T11-09-02-163Z-dcc96a3b.png'
im = Image.open(SRC).convert('RGB')
W, H = im.size
px = im.load()


def is_line(r, g, b):
    return (abs(r - g) < 18 and abs(g - b) < 18 and 110 < r < 225)


print('SIZE', W, H)
print('=== HORIZONTAL (x=125..W-5) ===')
scores = []
for y in range(0, H):
    n = sum(1 for x in range(125, W - 5) if is_line(*px[x, y]))
    scores.append((y, n))
print('peaks >700:', [y for y, n in scores if n > 700])
print('peaks >500:', [y for y, n in scores if n > 500])
print('=== VERTICAL (y=5..H-5) ===')
scores2 = []
for x in range(100, W):
    n = sum(1 for y in range(5, H - 5) if is_line(*px[x, y]))
    scores2.append((x, n))
print('peaks >350:', [(x, n) for x, n in scores2 if n > 350])
print('top 25:', sorted(scores2, key=lambda t: -t[1])[:25])
