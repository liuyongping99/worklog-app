# -*- coding: utf-8 -*-
"""把牛津布台账截图按行组/列块放大，供逐格识读。"""
import os
from PIL import Image

SRC = r'C:/Users/Administrator/.workbuddy/clipboard-images/clipboard-2026-11-14T10-13-32-997Z-3b15c382.png'
OUT = r'D:/WORKLOG-APP/tools/_crops_20261114_oxford'
os.makedirs(OUT, exist_ok=True)

im = Image.open(SRC).convert('RGB')
w, h = im.size
print('source size =', (w, h))

# 表格在图片上部 y 0 ~ 0.30h
blocks = [
    ('table_full_4x',   (0.10, 0.00, 1.00, 0.30), 4),
    ('table_left_8x',   (0.10, 0.00, 0.50, 0.30), 8),
    ('table_right_8x',  (0.46, 0.00, 1.00, 0.30), 8),
    ('stock_cols_10x',  (0.68, 0.00, 1.00, 0.30), 10),
    ('tree_5x',         (0.00, 0.25, 0.22, 1.00), 5),
    ('spec_brackets_12x', (0.36, 0.00, 0.50, 0.30), 12),
    ('model_col_10x',   (0.46, 0.00, 0.62, 0.30), 10),
]
for name, (l, t, r, b), scale in blocks:
    box = (int(l * w), int(t * h), int(r * w), int(b * h))
    crop = im.crop(box)
    big = crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, box, '->', big.size, p)
