# -*- coding: utf-8 -*-
"""PE板截图：关键单元格高倍特写（字形/空格/截断判定）"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T02-14-15-813Z-d393b625.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261116_peiban'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')

SPECS = [
    ('W01_name_30x',   (292, 32, 458, 55),   30),
    ('W08_name_30x',   (292, 165, 458, 188), 30),
    ('W09_model_30x',  (610, 184, 732, 207), 30),
    ('W12_aux_20x',    (920, 240, 1160, 265), 20),
    ('W12_auxqty_30x', (1148, 240, 1252, 264), 30),
    ('W24_model_30x',  (610, 469, 732, 492), 30),
    ('W24_units_20x',  (725, 469, 1030, 492), 20),
    ('W25_spec_30x',   (453, 488, 615, 511), 30),
    ('W25_model_30x',  (610, 488, 732, 511), 30),
    ('W25_auxqty_20x', (1148, 488, 1252, 511), 20),
    ('W_bottom_30x',   (160, 505, 500, 545), 30),
]
for name, box, scale in SPECS:
    c = im.crop(box)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name + '.png'))
    print(name, '->', big.size)
print('DONE')
