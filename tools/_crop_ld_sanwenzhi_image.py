# -*- coding: utf-8 -*-
"""LD特软三文治 截图分块放大（6 行）"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T07-50-38-370Z-df876215.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_ld_sanwenzhi'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
print('SIZE', im.size)


def crop(name, box, scale):
    x = im.crop(box)
    big = x.resize((x.width * scale, x.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, box, '->', big.size, p)


crop('full_2x',      (0, 0, 1325, 643), 2)
crop('full_4x',      (0, 0, 1325, 200), 4)
crop('header_10x',   (160, 0, 1325, 42), 10)
crop('table_8x',     (160, 14, 1325, 150), 8)
crop('left_8x',      (160, 14, 690, 150), 8)
crop('right_8x',     (640, 14, 1325, 150), 8)
crop('left_16x',     (160, 14, 690, 150), 16)
crop('right_16x',    (640, 14, 1325, 150), 16)
crop('tree_8x',      (0, 300, 205, 500), 8)
crop('bottom_12x',   (160, 120, 1325, 175), 12)
print('DONE')
