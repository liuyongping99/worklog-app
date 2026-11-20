# -*- coding: utf-8 -*-
"""封箱胶台账：按绝对行坐标做无重叠列拼接 + 单列高倍特写（只读）。

原图 1315x469；表头 y=17..36；数据行 i: 36+(i-1)*19 .. 36+i*19，共 23 行。
列边界（原图 x，经 8x 分块图核对）：
  行号 151..191 | 编号 191..294 | 品名 294..456 | 规格 456..612
  型号 612..716 | 基本单位 716..818 | 基本条码 818..929
  辅助单位 929..1008 | 库存 1008..1110 | 辅助数量 1110..1228
  预设售价1 1228..1315
"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-14T11-08-57-827Z-3be8f730.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261114_fengxiangjiao'
im = Image.open(SRC).convert('RGB')
W, H = im.size
os.makedirs(OUT, exist_ok=True)

COLS = {
    'no':    (151, 191),
    'code':  (191, 294),
    'name':  (294, 456),
    'spec':  (456, 612),
    'model': (612, 716),
    'base':  (716, 818),
    'bar':   (818, 929),
    'aux':   (929, 1008),
    'stock': (1008, 1110),
    'auxq':  (1110, 1228),
    'price': (1228, 1315),
}
GAP = 8
SEGMENTS = [('01_08', 17, 188), ('09_16', 188, 340), ('17_23', 340, min(H, 473))]


def row_y(i):
    return 36 + (i - 1) * 19, 36 + i * 19


def join(tag, y0, y1, keys, scale, suffix=''):
    strips = []
    for k in keys:
        x0, x1 = COLS[k]
        strips.append(im.crop((x0, y0, x1, y1)))
        if k != keys[-1]:
            strips.append(Image.new('RGB', (GAP, y1 - y0), (240, 240, 240)))
    w = sum(s.width for s in strips)
    canvas = Image.new('RGB', (w, y1 - y0), 'white')
    x = 0
    for s in strips:
        canvas.paste(s, (x, 0))
        x += s.width
    big = canvas.resize((canvas.width * scale, canvas.height * scale), Image.Resampling.LANCZOS)
    p = os.path.join(OUT, '%s_%s%s.png' % (tag, suffix or '', '%dx' % scale))
    big.save(p)
    print(p, '|', canvas.size, '->', big.size)


print('SIZE', W, H)
for tag, y0, y1 in SEGMENTS:
    # A: 行号+编号+品名+规格+型号（逐行左半全字段）
    join('A_' + tag, y0, y1, ['no', 'code', 'name', 'spec', 'model'], 10)
    # B: 行号+基本单位+辅助单位+库存+辅助数量（逐行右半关键字段）
    join('B_' + tag, y0, y1, ['no', 'base', 'aux', 'stock', 'auxq'], 12)
    # C: 行号+规格+型号（放大）
    join('C_' + tag, y0, y1, ['no', 'spec', 'model'], 14)
print('DONE')
