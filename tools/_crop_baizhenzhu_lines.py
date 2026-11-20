# -*- coding: utf-8 -*-
"""定位白色珍珠棉截图表格行边界 + 竖线（像素投影）"""
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-37-39-049Z-c92282a0.png'
im = Image.open(SRC).convert('L')
a = np.asarray(im, dtype=np.int16)
H, W = a.shape
print('size WxH =', W, H)

# 表格数据区从 x≈160 起（跳过左侧树），统计每行深色像素找横线
x0, x1 = 160, min(W, 1370)
row_dark = (a[:, x0:x1] < 200).sum(axis=1)
lines = [y for y in range(H) if row_dark[y] > (x1-x0)*0.5]
print('H-LINES (row_dark>50%):', lines)

# 打印所有高值行
print('--- rows with dark>200 ---')
for y in range(H):
    if row_dark[y] > 200:
        print(' y=%3d dark=%d' % (y, row_dark[y]))

# 竖线：表格 y 区域
y0, y1 = 12, 470
col_dark = (a[y0:y1, :] < 200).sum(axis=0)
vlines = [x for x in range(W) if col_dark[x] > (y1-y0)*0.5]
merged = []
for x in vlines:
    if merged and x - merged[-1][-1] <= 2:
        merged[-1].append(x)
    else:
        merged.append([x])
print('V-LINES:', [int(sum(g)/len(g)) for g in merged])
