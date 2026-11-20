# -*- coding: utf-8 -*-
"""电油截图分块放大（源 1313x432）"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-15-33-181Z-2e7766fd.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_dianyou'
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


crop('full_2x', (0, 0, W, 120), 2)
crop('header_6x', (110, 0, W, 30), 6)
crop('rows_left_6x', (110, 10, 700, 80), 6)
crop('rows_right_6x', (640, 10, W, 80), 6)
crop('rows_left_12x', (110, 8, 620, 75), 12)
crop('rows_right_12x', (610, 8, 1140, 75), 12)
crop('rows_far_right_12x', (1080, 8, W, 75), 12)
crop('tree_6x', (0, 130, 180, 300), 6)
print('DONE')
