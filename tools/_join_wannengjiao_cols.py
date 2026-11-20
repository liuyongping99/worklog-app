# -*- coding: utf-8 -*-
"""万能胶台账：规格/型号/品名整列 12x 特写 + 行号与数量列拼接（防串行）。"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-14T10-40-57-082Z-ade05087.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261114_wannengjiao'
im = Image.open(SRC).convert('RGB')
W, H = im.size
os.makedirs(OUT, exist_ok=True)


def crop(name, box, scale):
    x0, y0, x1, y1 = box
    b = (int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H))
    c = im.crop(b)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, b, '->', big.size, p)


def join(name, cols, y0, y1, scale):
    parts = [im.crop((int(a * W), y0, int(b * W), y1)) for a, b in cols]
    w = sum(p.width for p in parts)
    h = y1 - y0
    canvas = Image.new('RGB', (w, h), 'white')
    x = 0
    for p in parts:
        canvas.paste(p, (x, 0))
        x += p.width
    big = canvas.resize((w * scale, h * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(name, (y0, y1), '->', big.size, p)


# 17 行数据区约 y=25..353，每行 ~19.3px
crop('names_all_12x', (0.245, 0.044, 0.355, 0.625), 12)
crop('spec_model_all_12x', (0.345, 0.044, 0.590, 0.625), 12)
crop('spec_all_16x', (0.348, 0.044, 0.490, 0.625), 16)
crop('model_all_16x', (0.485, 0.044, 0.590, 0.625), 16)

for tag, y0, y1 in [('01_09', 25, 199), ('10_17', 199, 355)]:
    join('right_join_%s_10x' % tag,
         [(0.135, 0.175), (0.705, 0.790), (0.780, 0.870), (0.860, 0.950)],
         y0, y1, 10)
    join('left_join_%s_8x' % tag,
         [(0.135, 0.175), (0.175, 0.255), (0.250, 0.355),
          (0.348, 0.490), (0.485, 0.590)],
         y0, y1, 8)

# 单列 16x 分段特写（无重叠，确认字形与空格）+ 数量列无重叠拼接
for tag, ya, yb in [('01_09', 0.044, 0.350), ('10_17', 0.350, 0.624)]:
    crop('names_%s_16x' % tag, (0.245, ya, 0.355, yb), 16)
    crop('spec_%s_16x' % tag, (0.345, ya, 0.490, yb), 16)
    crop('model_%s_16x' % tag, (0.485, ya, 0.590, yb), 16)
    join('qty_%s_12x' % tag,
         [(0.135, 0.172), (0.715, 0.780), (0.785, 0.865), (0.865, 0.945)],
         int(ya * H), int(yb * H), 12)

# 品名列放宽到 0.195（避免左侧裁字）
crop('names_wide_01_09_16x', (0.195, 0.044, 0.355, 0.350), 16)
crop('names_wide_10_17_16x', (0.195, 0.350, 0.355, 0.624), 16)
# 单格 24x：第6/8/13/17 行规格，第13 行型号
for tag, ya, yb in [('r06', 0.2115, 0.2475), ('r08', 0.2795, 0.3155),
                    ('r13', 0.4495, 0.4855), ('r17', 0.5855, 0.6215)]:
    crop('spec_cell_%s_24x' % tag, (0.345, ya, 0.490, yb), 24)
    crop('model_cell_%s_24x' % tag, (0.485, ya, 0.590, yb), 24)

# 型号列左边界放宽（0.465），避免裁掉「祺瑞/多正/巨轮」前缀
crop('model_wide_01_09_16x', (0.465, 0.044, 0.590, 0.350), 16)
crop('model_wide_10_17_16x', (0.465, 0.350, 0.590, 0.624), 16)
# 基本单位 + 辅助单位 两列拼接（确认第15行是否真空）
join('units_all_14x', [(0.135, 0.172), (0.580, 0.650), (0.710, 0.790)],
     25, 355, 14)
# 第5-7行品名后三字并排对比：单面胶 / 单边胶
crop('names_face_05_07_24x', (0.275, 0.179, 0.355, 0.281), 24)
print('DONE3')
