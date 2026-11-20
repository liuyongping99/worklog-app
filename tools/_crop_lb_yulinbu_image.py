# -*- coding: utf-8 -*-
"""LB鱼鳞布特软 截图分块放大图（源 1347x709）"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-15T07-13-02-906Z-59011366.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261115_lb_yulinbu'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
W, H = im.size
print('SRC', im.size)


def crop(name, box, scale):
    x0, y0, x1, y1 = box
    b = (int(x0 * W) if x0 <= 1 else int(x0),
         int(y0 * H) if y0 <= 1 else int(y0),
         int(x1 * W) if x1 <= 1 else int(x1),
         int(y1 * H) if y1 <= 1 else int(y1))
    p = im.crop(b)
    big = p.resize((p.width * scale, p.height * scale), Image.Resampling.LANCZOS)
    path = os.path.join(OUT, name + '.png')
    big.save(path)
    print(name, b, '->', big.size)


crop('full_2x', (0, 0, 1, 1), 2)
crop('header_10x', (0.125, 0.000, 1.000, 0.045), 10)
crop('tree_8x', (0.000, 0.450, 0.150, 0.900), 8)

SEG = [('01_09', 0.020, 0.255), ('10_18', 0.250, 0.485),
       ('19_27', 0.480, 0.715), ('28_35', 0.710, 0.995)]
for tag, ya, yb in SEG:
    crop('left_%s_8x' % tag, (0.125, ya, 0.500, yb), 8)
    crop('right_%s_8x' % tag, (0.480, ya, 1.000, yb), 8)

# 单列整列（用于逐格确认规格 / 型号 / 数量）
crop('spec_all_10x', (0.325, 0.020, 0.465, 0.995), 10)
crop('model_all_10x', (0.455, 0.020, 0.585, 0.995), 10)
crop('units_all_10x', (0.545, 0.020, 0.760, 0.995), 10)
crop('qty_all_10x', (0.740, 0.020, 0.930, 0.995), 10)
print('DONE')
