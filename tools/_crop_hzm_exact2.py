# -*- coding: utf-8 -*-
"""精确行边界：用截图右侧空白列区的横向网格线（浅灰）投影。"""
from pathlib import Path
from PIL import Image
import numpy as np

SRC = r"C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-02-39-969Z-d0f75958.png"
OUT = Path(r"D:\WORKLOG-APP\tools\_crops_20261118_heizhenzhumian")
im = Image.open(SRC)
rgb = np.asarray(im)
# 表格网格线是浅灰 (~190-220)，取 x=200..1340 区域，找"非白"像素比例高的 y
band = rgb[:, 200:1340, :].mean(axis=2)
for th in (245, 240, 235, 230, 225):
    dark = (band < th).sum(axis=1)
    top = sorted(range(len(dark)), key=lambda y: dark[y], reverse=True)[:30]
    print("th", th, "top y:", sorted(top))

# 用 th=240，暗像素 > 50% 宽度
dark = (band < 240).sum(axis=1)
cand = [y for y in range(20, 470) if dark[y] > (1340 - 200) * 0.5]
lines = []
for y in cand:
    if lines and y - lines[-1] <= 2:
        continue
    lines.append(y)
print("LINES th240:", lines)
print("HEIGHTS:", [lines[i+1]-lines[i] for i in range(len(lines)-1)])
