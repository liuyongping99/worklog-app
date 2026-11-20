# -*- coding: utf-8 -*-
"""B级潜水料截图：像素投影定位行边界 + 分块放大。"""
from pathlib import Path
from PIL import Image
import numpy as np

SRC = r"C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-14-10-465Z-01369ae9.png"
OUT = Path(r"D:\WORKLOG-APP\tools\_crops_20261118_bjqianshui")
OUT.mkdir(parents=True, exist_ok=True)
im = Image.open(SRC)
print("SIZE", im.size)
rgb = np.asarray(im)
band = rgb[:, 200:1330, :].mean(axis=2)
dark = (band < 240).sum(axis=1)
# 找贯穿横线：暗像素 > 60% 宽度
cand = [y for y in range(len(dark)) if dark[y] > (1330 - 200) * 0.6]
lines = []
for y in cand:
    if lines and y - lines[-1] <= 2:
        continue
    lines.append(y)
print("LINES:", lines)
print("HEIGHTS:", [lines[i+1]-lines[i] for i in range(len(lines)-1)])

# 找表头下沿：取 >=20 的横线序列中，间距稳定的那段作为数据行
# 数据行通常等距 19px 左右
seq = [y for y in lines if y >= 20]
print("SEQ:", seq)

# 目测：数据行从表头下沿开始；用间距众数推断
import statistics
diffs = [seq[i+1]-seq[i] for i in range(len(seq)-1)]
print("DIFFS:", diffs)
mode = statistics.mode(diffs) if diffs else 19
print("MODE:", mode)

# 从 seq 中找最长等差（步长=mode）链作为数据行边界
best = []
for start in seq:
    chain = [start]
    y = start
    while y + mode in seq:
        y += mode
        chain.append(y)
    if len(chain) > len(best):
        best = chain
print("BEST CHAIN:", best, "len", len(best))
