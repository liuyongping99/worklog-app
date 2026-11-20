# -*- coding: utf-8 -*-
"""封箱胶 台账截图分块放大（只读，产出 tools/_crops_20261114_fengxiangjiao/）"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-14T11-08-57-827Z-3be8f730.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261114_fengxiangjiao'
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
crop('header_10x', (0.10, 0.00, 1.00, 0.08), 10)
crop('tree_8x', (0.00, 0.00, 0.14, 1.00), 8)
# 表格：23 行分三段（1-8 / 9-16 / 17-23），左右各半
crop('left_01_08_8x', (0.115, 0.035, 0.560, 0.360), 8)
crop('left_09_16_8x', (0.115, 0.345, 0.560, 0.700), 8)
crop('left_17_23_8x', (0.115, 0.685, 0.560, 1.000), 8)
crop('right_01_08_8x', (0.545, 0.035, 1.000, 0.360), 8)
crop('right_09_16_8x', (0.545, 0.345, 1.000, 0.700), 8)
crop('right_17_23_8x', (0.545, 0.685, 1.000, 1.000), 8)
print('DONE')
