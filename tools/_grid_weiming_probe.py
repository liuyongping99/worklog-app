# -*- coding: utf-8 -*-
"""伟明(2行)截图：网格线投影实测（水平 / 垂直）"""
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T05-01-07-988Z-d586d8a4.png'
im = Image.open(SRC).convert('RGB')
W, H = im.size
px = im.load()


def is_line(r, g, b):
    return (abs(r - g) < 18 and abs(g - b) < 18 and 110 < r < 225)


print('SIZE', W, H)
print('=== HORIZONTAL (x=160..W-5) ===')
scores = []
for y in range(0, 120):
    n = sum(1 for x in range(160, W - 5) if is_line(*px[x, y]))
    scores.append((y, n))
print('peaks >1000:', [y for y, n in scores if n > 1000])
print('peaks >900:', [y for y, n in scores if n > 900])
print('top 30:', sorted(scores, key=lambda t: -t[1])[:30])
print('=== VERTICAL (y=5..95) ===')
scores2 = []
for x in range(150, W):
    n = sum(1 for y in range(5, 95) if is_line(*px[x, y]))
    scores2.append((x, n))
print('peaks >60:', [(x, n) for x, n in scores2 if n > 60])
print('top 30:', sorted(scores2, key=lambda t: -t[1])[:30])
