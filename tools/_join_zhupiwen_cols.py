# -*- coding: utf-8 -*-
"""把行号 / 编号 / 规格 / 库存 / 辅助数量 拼到一张图上，逐行核对不串行。"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-14T10-21-28-203Z-a75014dd.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261114_zhupiwen'
im = Image.open(SRC).convert('RGB')
W, H = im.size
os.makedirs(OUT, exist_ok=True)

# 不重叠的四段，每段 9 行；行号由图片本身给出
SEGS = [('01_09', 25, 199), ('10_18', 199, 373),
        ('19_27', 373, 548), ('28_36', 548, 722)]
# 行号 | 编号 | 规格(含左边界) | 库存数量 | 辅助数量
COLS = [(0.120, 0.175), (0.170, 0.260), (0.300, 0.500),
        (0.785, 0.875), (0.870, 0.960)]

for tag, y0, y1 in SEGS:
    parts = [im.crop((int(x0 * W), y0, int(x1 * W), y1)) for x0, x1 in COLS]
    w = sum(p.width for p in parts)
    h = y1 - y0
    canvas = Image.new('RGB', (w, h), 'white')
    x = 0
    for p in parts:
        canvas.paste(p, (x, 0))
        x += p.width
    big = canvas.resize((w * 6, h * 6), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, 'join_%s_6x.png' % tag)
    big.save(p)
    print(tag, (y0, y1), '->', big.size, p)

# 边界行（8-12 / 14-18）二次确认：行号 + 库存数量 + 辅助数量，12x
for tag, y0, y1 in [('08_12', 160, 257), ('14_18', 296, 393)]:
    cols = [(0.120, 0.175), (0.755, 0.875), (0.870, 0.960)]
    parts = [im.crop((int(x0 * W), y0, int(x1 * W), y1)) for x0, x1 in cols]
    w = sum(p.width for p in parts)
    h = y1 - y0
    canvas = Image.new('RGB', (w, h), 'white')
    x = 0
    for p in parts:
        canvas.paste(p, (x, 0))
        x += p.width
    big = canvas.resize((w * 12, h * 12), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, 'rows_%s_12x.png' % tag)
    big.save(p)
    print('rows_' + tag, (y0, y1), '->', big.size, p)
print('DONE')
