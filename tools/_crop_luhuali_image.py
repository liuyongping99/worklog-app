# -*- coding: utf-8 -*-
"""露华里截图分块放大（源 1312x455）"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-26-07-366Z-5be84e11.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_luhuali'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
W, H = im.size
print('SIZE', W, H)


def crop(name, box, scale):
    x = im.crop(box)
    big = x.resize((x.width * scale, x.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, box, '->', big.size)


crop('full_2x', (0, 0, W, 350), 2)
crop('header_6x', (120, 0, W, 30), 6)
crop('left_01_08_8x', (120, 8, 640, 180), 8)
crop('left_09_16_8x', (120, 170, 640, 345), 8)
crop('right_01_08_8x', (600, 8, W, 180), 8)
crop('right_09_16_8x', (600, 170, W, 345), 8)
crop('tree_6x', (0, 270, 180, 455), 6)
print('DONE')
