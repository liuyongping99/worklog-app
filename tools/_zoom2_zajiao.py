# -*- coding: utf-8 -*-
"""杂胶：底部第37行收口特写 + 关键单格"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-46-43-735Z-8db4352a.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_zajiao'
im = Image.open(SRC).convert('RGB')

for name, box, scale in [
    ('Z_row37_left_30x', (125, 716, 620, 735), 30),
    ('Z_row37_all_16x', (125, 716, 1310, 735), 16),
    ('Z_row36_37_20x', (125, 695, 1310, 735), 20),
    ('Z_r24_code_30x', (150, 471, 290, 490), 30),
    ('Z_r24_spec_30x', (440, 471, 720, 490), 30),
]:
    c = im.crop(box)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name + '.png'))
    print(name, box, '->', big.size)
print('DONE')
