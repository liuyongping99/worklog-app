# -*- coding: utf-8 -*-
"""猪皮纹HA 台账截图分块放大（只读，产出到 tools/_crops_20261114_zhupiwen/）"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-14T10-21-28-203Z-a75014dd.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261114_zhupiwen'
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


# 行分段：表头约 0..0.038，36 行 => 每段 9 行
SEGS = [
    ('01_09', 0.036, 0.280),
    ('10_18', 0.276, 0.520),
    ('19_27', 0.516, 0.760),
    ('28_36', 0.756, 1.000),
]
for tag, y0, y1 in SEGS:
    crop(f'left_{tag}_8x', (0.120, y0, 0.570, y1), 8)
    crop(f'right_{tag}_8x', (0.560, y0, 1.000, y1), 8)

crop('header_10x', (0.120, 0.000, 1.000, 0.045), 10)
crop('tree_6x', (0.000, 0.220, 0.150, 1.000), 6)
crop('spec_all_10x', (0.345, 0.036, 0.495, 1.000), 10)
crop('stock_all_10x', (0.775, 0.036, 0.960, 1.000), 10)

# 规格 / 型号 / 品名 精细特写（确认 057# 071# 070# 055# 与分隔符字形）
crop('spec_01_05_12x', (0.350, 0.035, 0.500, 0.170), 12)
crop('spec_06_10_12x', (0.350, 0.165, 0.500, 0.310), 12)
crop('spec_11_20_12x', (0.350, 0.300, 0.500, 0.570), 12)
crop('spec_21_36_12x', (0.350, 0.565, 0.500, 1.000), 12)
crop('model_all_12x', (0.480, 0.035, 0.575, 1.000), 12)
crop('names_all_10x', (0.250, 0.035, 0.365, 1.000), 10)
crop('tree_top_8x', (0.000, 0.300, 0.160, 0.620), 8)
# 规格列左边界放宽，确认 057#/071#/070#/055# 前是否还有颜色汉字
crop('spec_wide_01_10_12x', (0.280, 0.035, 0.500, 0.310), 12)
crop('spec_wide_11_20_12x', (0.280, 0.300, 0.500, 0.570), 12)
crop('spec_wide_21_36_12x', (0.280, 0.565, 0.500, 1.000), 12)
print('DONE')
