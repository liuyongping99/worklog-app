# -*- coding: utf-8 -*-
"""裁切卷装海绵330截图：按精确网格线分块。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T11-27-08-153Z-eaaf0c8c.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_330'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')

# 精确列边界（灰度投影 n=227 全长网格线）
CB = [253, 294, 375, 536, 693, 833, 928, 1029, 1130, 1253, 1354, 1415]
# 精确行边界：表头 7..29，数据 29..239 每 19px
RB = [29, 49, 68, 87, 106, 125, 144, 163, 182, 201, 220, 239]

# 列组
GROUPS = {
    'c1': (253, 536, '行号/编号/全名'),
    'c2': (536, 833, '规格/型号'),
    'c3': (833, 1130, '基本单位/条码/辅助单位'),
    'c4': (1130, 1415, '库存/辅助数量/售价'),
}
for gi, (r0, r1) in enumerate([(0, 6), (6, 12)], 1):
    y0, y1 = RB[r0], RB[min(r1, 11)]
    for tag, (x0, x1, _) in GROUPS.items():
        c = im.crop((x0, y0, x1, y1))
        c.resize((c.width*6, c.height*6), Image.LANCZOS).save(os.path.join(OUT, 'g%d_%s_6x.png' % (gi, tag)))

# 整行 3x（行1..11）
for i in range(11):
    c = im.crop((253, RB[i], 1415, RB[i+1]))
    c.resize((c.width*3, c.height*3), Image.LANCZOS).save(os.path.join(OUT, 'row%02d_3x.png' % (i+1)))

# 关键单元格 12x
CELLS = {
    'code': (294, 375),
    'name': (375, 536),
    'spec': (536, 693),
    'model': (693, 833),
    'unit': (833, 928),
    'barcode': (928, 1029),
    'auxunit': (1029, 1130),
    'stock': (1130, 1253),
    'auxqty': (1253, 1354),
}
for i in range(11):
    y0, y1 = RB[i], RB[i+1]
    for tag, (x0, x1) in CELLS.items():
        c = im.crop((x0, y0, x1, y1))
        c.resize((c.width*10, c.height*10), Image.LANCZOS).save(os.path.join(OUT, '%s_row%02d_10x.png' % (tag, i+1)))

# 编号列整列 12x
c = im.crop((294, RB[0], 375, RB[11]))
c.resize((c.width*12, c.height*12), Image.LANCZOS).save(os.path.join(OUT, 'codes_12x.png'))
print('done, rows', RB, 'cols', CB)
