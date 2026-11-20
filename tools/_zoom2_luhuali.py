# -*- coding: utf-8 -*-
"""露华里：型号括号字形特写"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-26-07-366Z-5be84e11.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_luhuali'
im = Image.open(SRC).convert('RGB')

for name, box, scale in [
    ('Z_r02_model_60x', (605, 54, 722, 73), 60),
    ('Z_r02_bracket_90x', (625, 54, 685, 73), 90),
    ('Z_r10_spec_60x', (448, 206, 605, 225), 60),
    ('Z_r06_model_60x', (605, 130, 680, 149), 60),
]:
    c = im.crop(box)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name + '.png'))
    print(name, box, '->', big.size)
print('DONE')
