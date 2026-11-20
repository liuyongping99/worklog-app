# -*- coding: utf-8 -*-
"""PP板(30行)截图：网格线投影实测（水平 / 垂直）"""
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T02-59-06-810Z-ab20fac5.png'
im = Image.open(SRC).convert('RGB')
W, H = im.size
px = im.load()


def is_line(r, g, b):
    return (abs(r - g) < 18 and abs(g - b) < 18 and 110 < r < 225)


print('SIZE', W, H)
print('=== HORIZONTAL (x=140..W-5) ===')
scores = []
for y in range(0, H):
    n = sum(1 for x in range(140, W - 5) if is_line(*px[x, y]))
    scores.append((y, n))
print('peaks >900:', [y for y, n in scores if n > 900])
print('peaks >700:', [y for y, n in scores if n > 700])
print('top 45:', sorted(scores, key=lambda t: -t[1])[:45])
print('=== VERTICAL (y=5..H-5) ===')
scores2 = []
for x in range(110, W):
    n = sum(1 for y in range(5, H - 5) if is_line(*px[x, y]))
    scores2.append((x, n))
print('peaks >400:', [(x, n) for x, n in scores2 if n > 400])
print('top 40:', sorted(scores2, key=lambda t: -t[1])[:40])
