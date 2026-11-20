# -*- coding: utf-8 -*-
"""定位胶骨截图表格行边界 + 竖线（像素投影）"""
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-49-25-747Z-768b4e64.png'
im = Image.open(SRC).convert('L')
a = np.asarray(im, dtype=np.int16)
H, W = a.shape
print('size WxH =', W, H)

# 表格数据区从 x≈165 起（跳过左侧树），统计每行深色像素找横线
x0, x1 = 165, min(W, 1370)
row_dark = (a[:, x0:x1] < 200).sum(axis=1)
lines = [y for y in range(H) if row_dark[y] > (x1-x0)*0.5]
print('H-LINES (row_dark>50%):', lines)
print('--- rows with dark>400 ---')
for y in range(H):
    if row_dark[y] > 400:
        print(' y=%3d dark=%d' % (y, row_dark[y]))

# 竖线
y0, y1 = 12, 700
col_dark = (a[y0:y1, :] < 200).sum(axis=0)
vlines = [x for x in range(W) if col_dark[x] > (y1-y0)*0.45]
merged = []
for x in vlines:
    if merged and x - merged[-1][-1] <= 2:
        merged[-1].append(x)
    else:
        merged.append([x])
print('V-LINES:', [int(sum(g)/len(g)) for g in merged])
