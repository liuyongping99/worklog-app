# -*- coding: utf-8 -*-
"""万能胶台账：按绝对像素行高做单行特写，收口品名/规格/单位歧义。"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-14T10-40-57-082Z-ade05087.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261114_wannengjiao'
im = Image.open(SRC).convert('RGB')
W, H = im.size
os.makedirs(OUT, exist_ok=True)
ROW_H = 19.4
TOP = 25


def cell(name, x0, x1, n0, n1, scale):
    y0 = int(TOP + (n0 - 1) * ROW_H) - 1
    y1 = int(TOP + n1 * ROW_H) + 1
    b = (int(x0 * W), y0, int(x1 * W), y1)
    c = im.crop(b)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, b, '->', big.size, p)


# 品名第5-7行并排（确认「单面胶 / 单边胶」）
cell('final_names_05_07', 0.200, 0.300, 5, 7, 24)
# 单位列第14-17行（确认第15行是否空）
cell('final_units_14_17', 0.550, 0.800, 14, 17, 18)
# 规格单行：5/6/7/8/13/17
for n in (5, 6, 7, 8, 13, 17):
    cell('final_spec_r%02d' % n, 0.345, 0.490, n, n, 24)
print('DONE')
