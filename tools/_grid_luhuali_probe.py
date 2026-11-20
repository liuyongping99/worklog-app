# -*- coding: utf-8 -*-
"""露华里截图：网格线投影实测（水平 / 垂直）"""
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-26-07-366Z-5be84e11.png'
im = Image.open(SRC).convert('RGB')
W, H = im.size
px = im.load()


def is_line(r, g, b):
    # 近灰、非白、非深蓝文字
    return (abs(r - g) < 18 and abs(g - b) < 18 and 110 < r < 225)


print('SIZE', W, H)
print('=== HORIZONTAL (x=125..1300, count of grey line pixels) ===')
scores = []
for y in range(0, 360):
    n = sum(1 for x in range(125, 1300) if is_line(*px[x, y]))
    scores.append((y, n))
peaks = [(y, n) for y, n in scores if n > 700]
print('peaks >700:', peaks)
print('top 40:', sorted(scores, key=lambda t: -t[1])[:40])

print()
print('=== VERTICAL (y=8..335, count of grey line pixels) ===')
scores2 = []
for x in range(120, W):
    n = sum(1 for y in range(8, 335) if is_line(*px[x, y]))
    scores2.append((x, n))
peaks2 = [(x, n) for x, n in scores2 if n > 150]
print('peaks >150:', peaks2)
print('top 40:', sorted(scores2, key=lambda t: -t[1])[:40])
