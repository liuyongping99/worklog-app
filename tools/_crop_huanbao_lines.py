# -*- coding: utf-8 -*-
"""定位环保潜水料截图表格行边界（像素投影）"""
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-27-51-991Z-ae96649c.png'
im = Image.open(SRC).convert('L')
a = np.asarray(im, dtype=np.int16)
H, W = a.shape
print('size WxH =', W, H)

# 表格区大致 x=145..1080（按展示缩放估计），实际看图定位：数据行墨迹投影
# 用横向“深色像素数”判断表格横线（横线会让整行变暗）
# 先看 x 列方向墨迹分布，找表格左右边界
col_dark = (a < 200).sum(axis=0)
# 打印每 20px 的深色计数峰值区
peaks = [(x, int(col_dark[x])) for x in range(W) if col_dark[x] > 60]
if peaks:
    print('dark cols (>60) range:', peaks[0][0], '..', peaks[-1][0])

# 在表格主体区（跳过左侧树 x<145）统计每行的深色像素
x0, x1 = 150, min(W, 1360)
row_dark = (a[:, x0:x1] < 200).sum(axis=1)
# 找横线：深色计数显著高的行
lines = [y for y in range(H) if row_dark[y] > (x1-x0)*0.35]
print('candidate h-lines (row_dark>35%):', lines)

# 打印所有行的 row_dark 便于观察（只看有表格的 y 段）
for y in range(H):
    if row_dark[y] > 20:
        print(' y=%3d dark=%d' % (y, row_dark[y]))
