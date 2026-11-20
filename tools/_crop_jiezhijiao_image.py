# -*- coding: utf-8 -*-
"""接枝胶截图分块放大（源 1320x394）"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T08-54-28-920Z-29c1e043.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_jiezhijiao'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
W, H = im.size
print('SIZE', W, H)


def crop(name, box, scale):
    x = im.crop(box)
    big = x.resize((x.width * scale, x.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, box, '->', big.size, p)


crop('full_2x', (0, 0, W, 200), 2)
crop('full_4x', (0, 0, W, 120), 4)
crop('header_10x', (160, 12, W, 36), 10)
crop('left_01_03_8x', (160, 12, 700, 100), 8)
crop('right_01_03_8x', (640, 12, W, 100), 8)
crop('left_01_03_16x', (160, 12, 700, 100), 16)
crop('right_01_03_16x', (640, 12, W, 100), 16)
crop('tree_8x', (0, 130, 200, 394), 8)
crop('bottom_10x', (160, 85, W, 180), 10)
print('DONE')
