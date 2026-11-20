# -*- coding: utf-8 -*-
"""把 C料80度 台账截图按行组/列块放大，供逐格识读。"""
import os
from PIL import Image

SRC = r'C:/Users/Administrator/.workbuddy/clipboard-images/clipboard-2026-11-14T10-04-56-823Z-975222e3.png'
OUT = r'D:/WORKLOG-APP/tools/_crops_20261114_c80'
os.makedirs(OUT, exist_ok=True)

im = Image.open(SRC).convert('RGB')
w, h = im.size
print('source size =', (w, h))

# 表格在图片上半部分（y 0 ~ 0.32h 左右），左侧树占下半部分
blocks = [
    ('table_full_4x',      (0.08, 0.00, 1.00, 0.32), 4),
    ('table_left_8x',      (0.08, 0.00, 0.52, 0.32), 8),
    ('table_right_8x',     (0.48, 0.00, 1.00, 0.32), 8),
    ('spec_model_10x',     (0.30, 0.00, 0.70, 0.32), 10),
    ('stock_cols_10x',     (0.72, 0.00, 1.00, 0.32), 10),
]
for name, (l, t, r, b), scale in blocks:
    box = (int(l * w), int(t * h), int(r * w), int(b * h))
    crop = im.crop(box)
    big = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, box, '->', big.size, p)

# 左侧分类树单独放大，用于核对「回力胶 / B料80度 / C料」文字
box = (0, int(0.30 * h), int(0.20 * w), h)
crop = im.crop(box)
big = crop.resize((crop.width * 5, crop.height * 5), Image.LANCZOS)
p = os.path.join(OUT, 'tree_5x.png')
big.save(p)
print('tree_5x', box, '->', big.size, p)
