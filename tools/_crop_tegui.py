# -*- coding: utf-8 -*-
"""特规海绵截图：左侧分类树放大 + 全表网格投影 + 2x 整图。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T08-24-52-496Z-28904312.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_tegui'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('L')
w, h = im.size
px = im.load()
col = [0] * w
row = [0] * h
for y in range(h):
    for x in range(w):
        if px[x, y] < 235:
            col[x] += 1
            row[y] += 1

def peaks(arr, thresh):
    out, i = [], 0
    while i < len(arr):
        if arr[i] >= thresh:
            j = i
            while j + 1 < len(arr) and arr[j + 1] >= thresh:
                j += 1
            out.append((i, j, max(arr[i:j + 1])))
            i = j + 1
        else:
            i += 1
    return out

print('SIZE', w, h)
print('ROW LINES >=900:', [(a, b, m) for a, b, m in peaks(row, 900)])
print('COL LINES >=300:', [(a, b, m) for a, b, m in peaks(col, 300)])

src = Image.open(SRC)
for i, (y0, y1) in enumerate(((0, 260), (250, 510), (500, h)), 1):
    c = src.crop((0, y0, 170, y1))
    c.resize((c.width * 4, c.height * 4), Image.LANCZOS).save(
        os.path.join(OUT, 'tree_%d.png' % i))
c = src.crop((180, 0, w, h))
c.resize((c.width * 2, c.height * 2), Image.LANCZOS).save(
    os.path.join(OUT, 'full_2x.png'))
print('CROPS ->', OUT)
