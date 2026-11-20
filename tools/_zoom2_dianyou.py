# -*- coding: utf-8 -*-
"""电油截图二次精裁：规格/型号/最右列/树节点"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-15-33-181Z-2e7766fd.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_dianyou'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')


def crop(name, box, scale):
    x = im.crop(box)
    big = x.resize((x.width * scale, x.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, box, '->', big.size)


crop('spec_model_16x', (420, 8, 780, 75), 16)
crop('spec_model_24x', (420, 8, 700, 75), 24)
crop('code_name_16x', (140, 8, 470, 75), 16)
crop('far_right_16x', (1020, 8, 1313, 75), 16)
crop('tree_row_16x', (0, 185, 145, 235), 16)
print('DONE')
