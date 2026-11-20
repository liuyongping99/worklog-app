# -*- coding: utf-8 -*-
"""万能胶 台账截图分块放大（只读，产出 tools/_crops_20261114_wannengjiao/）"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-14T10-40-57-082Z-ade05087.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261114_wannengjiao'
im = Image.open(SRC).convert('RGB')
W, H = im.size
print('SIZE', W, H)
os.makedirs(OUT, exist_ok=True)


def crop(name, box, scale):
    x0, y0, x1, y1 = box
    b = (int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H))
    c = im.crop(b)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, b, '->', big.size, p)


crop('full_4x', (0.0, 0.0, 1.0, 1.0), 4)
crop('header_10x', (0.12, 0.00, 1.00, 0.07), 10)
crop('tree_6x', (0.00, 0.25, 0.16, 1.00), 6)
# 表格：17 行分两段（1-9 / 10-17），左右各半
crop('left_01_09_8x', (0.120, 0.045, 0.560, 0.520), 8)
crop('left_10_17_8x', (0.120, 0.500, 0.560, 1.000), 8)
crop('right_01_09_8x', (0.545, 0.045, 1.000, 0.520), 8)
crop('right_10_17_8x', (0.545, 0.500, 1.000, 1.000), 8)
print('DONE')
