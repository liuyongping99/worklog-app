# -*- coding: utf-8 -*-
"""电油截图三次精裁：辅助单位/库存数量/辅助数量 与 型号列"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T09-15-33-181Z-2e7766fd.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_dianyou'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')


def crop(name, box, scale):
    x = im.crop(box)
    big = x.resize((x.width * scale, x.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name + '.png'))
    print(name, box, '->', big.size)


crop('aux_stock_20x', (820, 8, 1160, 75), 20)
crop('barcode_aux_20x', (700, 8, 1010, 75), 20)
crop('spec_row2_30x', (425, 40, 640, 70), 30)
print('DONE')
