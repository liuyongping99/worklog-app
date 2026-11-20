# -*- coding: utf-8 -*-
"""杂胶截图：网格线投影实测（水平 / 垂直）"""
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-46-43-735Z-8db4352a.png'
im = Image.open(SRC).convert('RGB')
W, H = im.size
px = im.load()


def is_line(r, g, b):
    return (abs(r - g) < 18 and abs(g - b) < 18 and 110 < r < 225)


print('SIZE', W, H)
print('=== HORIZONTAL (x=125..1310) ===')
scores = []
for y in range(0, H):
    n = sum(1 for x in range(125, 1310) if is_line(*px[x, y]))
    scores.append((y, n))
peaks = [y for y, n in scores if n > 700]
print('peaks >700:', peaks)
print('=== VERTICAL (y=8..H-10) ===')
scores2 = []
for x in range(120, W):
    n = sum(1 for y in range(8, H - 10) if is_line(*px[x, y]))
    scores2.append((x, n))
print('peaks >400:', [(x, n) for x, n in scores2 if n > 400])
print('top 25:', sorted(scores2, key=lambda t: -t[1])[:25])
