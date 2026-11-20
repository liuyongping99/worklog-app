# -*- coding: utf-8 -*-
"""用水平网格线投影精确定位表格行边界，并按真实边界重裁左右列。"""
from pathlib import Path
from PIL import Image
import numpy as np

SRC = r"C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-02-39-969Z-d0f75958.png"
OUT = Path(r"D:\WORKLOG-APP\tools\_crops_20261118_heizhenzhumian")
im = Image.open(SRC)
a = np.asarray(im.convert("L"))
# 表格区 x 185..1350，统计每行灰暗像素比例（网格线是贯穿的深灰）
band = a[:, 185:1350]
dark = (band < 170).sum(axis=1)
# 打印候选横线 y（暗像素 > 列宽的 60%）
cand = [y for y in range(len(dark)) if dark[y] > (1350 - 185) * 0.6]
# 合并相邻
lines = []
for y in cand:
    if lines and y - lines[-1] <= 2:
        continue
    lines.append(y)
print("H-LINES:", lines)
print("ROW HEIGHTS:", [lines[i + 1] - lines[i] for i in range(len(lines) - 1)])

# 数据行 = 相邻横线之间；过滤高度 < 8 的
rows = []
for i in range(len(lines) - 1):
    y0, y1 = lines[i], lines[i + 1]
    if y1 - y0 >= 10 and y0 >= 20:
        rows.append((y0, y1))
print("DATA ROWS:", len(rows))
for idx, (y0, y1) in enumerate(rows, 1):
    im.crop((185, y0 + 1, 790, y1 - 1)).resize(((790 - 185) * 5, (y1 - y0 - 2) * 5), Image.LANCZOS).save(
        OUT / ("exact%02d_left_5x.png" % idx)
    )
    im.crop((790, y0 + 1, 1350, y1 - 1)).resize(((1350 - 790) * 5, (y1 - y0 - 2) * 5), Image.LANCZOS).save(
        OUT / ("exact%02d_right_5x.png" % idx)
    )
    print("  row%02d y=%d..%d (h=%d)" % (idx, y0, y1, y1 - y0))
