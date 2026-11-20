# -*- coding: utf-8 -*-
"""把腊光纸台账截图按「行组 × 左右列块」裁成 4x 放大图，供逐格识读。"""
import os
from PIL import Image

SRC = r'C:/Users/Administrator/.workbuddy/clipboard-images/clipboard-2026-11-14T08-23-30-352Z-3f066b9d.png'
OUT = r'D:/WORKLOG-APP/tools/_crops_20261114'
os.makedirs(OUT, exist_ok=True)

im = Image.open(SRC).convert('RGB')
w, h = im.size
print('source size =', (w, h))

# (name, left, top, right, bottom) in fractions
blocks = [
    ('top_left',    0.00, 0.00, 0.44, 0.53),
    ('top_right',   0.40, 0.00, 1.00, 0.53),
    ('bottom_left', 0.00, 0.48, 0.44, 1.00),
    ('bottom_right',0.40, 0.48, 1.00, 1.00),
]
for name, l, t, r, b in blocks:
    box = (int(l * w), int(t * h), int(r * w), int(b * h))
    crop = im.crop(box)
    big = crop.resize((crop.width * 4, crop.height * 4), Image.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, box, '->', big.size, p)

# 型号列单独再放大一档（文字最密，容易看错）
box = (int(0.40 * w), int(0.10 * h), int(0.66 * w), int(1.00 * h))
crop = im.crop(box)
big = crop.resize((crop.width * 6, crop.height * 6), Image.LANCZOS)
p = os.path.join(OUT, 'model_col_6x.png')
big.save(p)
print('model_col_6x', box, '->', big.size, p)

# 针对两处识读歧义再做高倍特写：行2 品名、行5 型号开头
extras = [
    ('names_1_4_8x', (140, 20, 480, 130), 8),
    ('names_5_8_8x', (140, 120, 480, 240), 8),
    ('model_5_8_8x', (500, 120, 800, 240), 8),
    ('stock_cols_8x', (900, 20, 1282, 130), 8),
    ('spec_model_1_4_8x', (400, 20, 700, 130), 8),
]
for name, box, scale in extras:
    crop = im.crop(box)
    big = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, box, '->', big.size, p)

