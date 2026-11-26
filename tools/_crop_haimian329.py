# -*- coding: utf-8 -*-
"""卷装海绵329(加密) 截图：网格投影 + 精确列组/行组 5x 放大，供逐格识读。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T06-35-24-257Z-df53fc7f.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_haimian329'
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
    out = []
    i = 0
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
print('ROW LINES:', [a for a, b, m in peaks(row, 700)])
print('COL LINES:', [a for a, b, m in peaks(col, 250)])

# 网格：表头 y 38-57，数据行 i = 57+(i-1)*19 .. 57+i*19
XGROUPS = [(174, 464), (464, 761), (761, 1058), (1058, 1343)]
YGROUPS = [(38, 171), (171, 304), (304, 437), (437, 470)]
for gi, (y0, y1) in enumerate(YGROUPS, 1):
    for cj, (x0, x1) in enumerate(XGROUPS, 1):
        c = Image.open(SRC).crop((x0, y0, x1, y1))
        c.resize((c.width * 5, c.height * 5), Image.LANCZOS).save(
            os.path.join(OUT, 'p_g%d_c%d.png' % (gi, cj)))

# 编号列单独放大（x 221-303，全部 21 行）
c = Image.open(SRC).crop((221, 38, 303, 460))
c.resize((c.width * 8, c.height * 8), Image.LANCZOS).save(
    os.path.join(OUT, 'codes_8x.png'))
print('CROPS ->', OUT)
