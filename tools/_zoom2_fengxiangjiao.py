# -*- coding: utf-8 -*-
"""封箱胶台账：放宽列边界的高倍特写 + 单格 24x（只读），收口字形歧义。"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-14T11-08-57-827Z-3be8f730.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261114_fengxiangjiao'
im = Image.open(SRC).convert('RGB')
W, H = im.size
os.makedirs(OUT, exist_ok=True)
print('SIZE', W, H)

SEG = [('01_08', 17, 188), ('09_16', 188, 340), ('17_23', 340, min(H, 473))]


def crop(name, box, scale):
    b = (int(box[0]), int(box[1]), int(box[2]), int(box[3]))
    c = im.crop(b)
    big = c.resize((c.width * scale, c.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(p, b, '->', big.size)


def join(name, cols, y0, y1, scale):
    strips = []
    for j, (x0, x1) in enumerate(cols):
        strips.append(im.crop((x0, y0, x1, y1)))
        if j != len(cols) - 1:
            strips.append(Image.new('RGB', (8, y1 - y0), (235, 235, 235)))
    w = sum(s.width for s in strips)
    cv = Image.new('RGB', (w, y1 - y0), 'white')
    x = 0
    for s in strips:
        cv.paste(s, (x, 0))
        x += s.width
    big = cv.resize((cv.width * scale, cv.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, name + '.png')
    big.save(p)
    print(p, cv.size, '->', big.size)


for tag, y0, y1 in SEG:
    # 规格单列（左边界放宽，含品名右缘）
    crop('spec_wide_%s_16x' % tag, (430, y0, 615, y1), 16)
    # 型号单列（右边界放宽到基本单位列，保证完整型号可见）
    crop('model_wide_%s_16x' % tag, (600, y0, 830, y1), 16)
    # 品名单列
    crop('name_%s_16x' % tag, (285, y0, 460, y1), 16)
    # 行号+编号+基本单位+辅助单位+库存+辅助数量（行号与辅助单位均放宽）
    join('D_%s_12x' % tag,
         [(140, 205), (191, 294), (716, 818), (900, 1008),
          (1008, 1110), (1110, 1228)], y0, y1, 12)

# 是否还有第 24 行：表格底部
crop('bottom_edge_12x', (130, 440, 1315, 469), 12)

# 单格 24x：行1/2/8/9/17 的规格+型号（行 i: 36+(i-1)*19 .. 36+i*19）
for i in (1, 2, 4, 7, 8, 9, 10, 16, 17, 18, 19, 21, 23):
    y0, y1 = 36 + (i - 1) * 19, 36 + i * 19
    crop('cell_r%02d_24x' % i, (430, y0, 830, y1), 24)
print('DONE')
