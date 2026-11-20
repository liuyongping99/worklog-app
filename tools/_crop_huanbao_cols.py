# -*- coding: utf-8 -*-
"""找表格竖线列边界并裁切"""
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-27-51-991Z-ae96649c.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261118_huanbao'
import os
os.makedirs(OUT, exist_ok=True)

im = Image.open(SRC).convert('L')
a = np.asarray(im, dtype=np.int16)
H, W = a.shape

# 表格 y 区域 12..149，统计每列深色像素（竖线会高）
y0, y1 = 12, 150
col_dark = (a[y0:y1, :] < 200).sum(axis=0)
# 竖线：深色计数 > 60% 行高
vlines = [x for x in range(W) if col_dark[x] > (y1-y0)*0.6]
# 合并相邻
merged = []
for x in vlines:
    if merged and x - merged[-1][-1] <= 2:
        merged[-1].append(x)
    else:
        merged.append([x])
print('vertical lines:', [int(sum(g)/len(g)) for g in merged])

B = [35, 54, 73, 92, 111, 130, 149]  # 7 条边界，6 行
# 列边界用检测到的竖线；若无则按等分兜底
cols = [int(sum(g)/len(g)) for g in merged]
print('cols=', cols)

# 全宽裁每行
for i in range(6):
    ya, yb = B[i], B[i+1]
    im.crop((150, ya+1, 1085, yb-1)).resize(((1085-150)*4, (yb-ya-2)*4), Image.LANCZOS).save(
        os.path.join(OUT, 'row%02d_full_4x.png' % (i+1)))
    # 左半（编号/品名/规格/型号）
    im.crop((150, ya+1, 560, yb-1)).resize(((560-150)*6, (yb-ya-2)*6), Image.LANCZOS).save(
        os.path.join(OUT, 'row%02d_left_6x.png' % (i+1)))
    # 右半（单位/数量）
    im.crop((555, ya+1, 1085, yb-1)).resize(((1085-555)*6, (yb-ya-2)*6), Image.LANCZOS).save(
        os.path.join(OUT, 'row%02d_right_6x.png' % (i+1)))

# 分组拼图
for g,(s,e) in enumerate(((1,3),(4,6)),1):
    ya, yb = B[s-1], B[e]
    im.crop((150, ya+1, 1085, yb-1)).resize(((1085-150)*3, (yb-ya-1)*3), Image.LANCZOS).save(
        os.path.join(OUT, 'g%d_full_3x.png' % g))
    im.crop((150, ya+1, 560, yb-1)).resize(((560-150)*5, (yb-ya-1)*5), Image.LANCZOS).save(
        os.path.join(OUT, 'g%d_left_5x.png' % g))
    im.crop((555, ya+1, 1085, yb-1)).resize(((1085-555)*5, (yb-ya-1)*5), Image.LANCZOS).save(
        os.path.join(OUT, 'g%d_right_5x.png' % g))
print('done', len(os.listdir(OUT)))
