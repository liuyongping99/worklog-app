# -*- coding: utf-8 -*-
"""裁切卷装海绵324截图：投影定网格 + 分列组/整行/单元格放大。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T11-50-19-072Z-b2315553.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_324'
os.makedirs(OUT, exist_ok=True)
rgb = Image.open(SRC).convert('RGB')
g = rgb.convert('L').load()

# 投影确认的网格
CB = [248, 289, 370, 531, 688, 828, 923, 1024, 1125, 1248, 1349, 1410]
RB = [36, 55, 74, 93, 112, 131, 150, 169, 188, 207, 226, 245, 264, 283]

GROUPS = {
    'c1': (248, 531, '行号/编号/全名'),
    'c2': (531, 828, '规格/型号'),
    'c3': (828, 1125, '基本单位/条码/辅助单位'),
    'c4': (1125, 1410, '库存/辅助数量/售价'),
}
for gi, (r0, r1) in enumerate([(0, 7), (7, 13)], 1):
    y0, y1 = RB[r0], RB[r1]
    for tag, (x0, x1, _) in GROUPS.items():
        c = rgb.crop((x0, y0, x1, y1))
        c.resize((c.width*6, c.height*6), Image.LANCZOS).save(os.path.join(OUT, 'g%d_%s_6x.png' % (gi, tag)))

for i in range(13):
    c = rgb.crop((248, RB[i], 1410, RB[i+1]))
    c.resize((c.width*3, c.height*3), Image.LANCZOS).save(os.path.join(OUT, 'row%02d_3x.png' % (i+1)))

CELLS = {
    'code': (289, 370), 'name': (370, 531), 'spec': (531, 688),
    'model': (688, 828), 'unit': (828, 923), 'barcode': (923, 1024),
    'auxunit': (1024, 1125), 'stock': (1125, 1248), 'auxqty': (1248, 1349),
}
for i in range(13):
    y0, y1 = RB[i], RB[i+1]
    for tag, (x0, x1) in CELLS.items():
        c = rgb.crop((x0, y0, x1, y1))
        c.resize((c.width*10, c.height*10), Image.LANCZOS).save(os.path.join(OUT, '%s_row%02d_10x.png' % (tag, i+1)))

c = rgb.crop((289, RB[0], 370, RB[13]))
c.resize((c.width*12, c.height*12), Image.LANCZOS).save(os.path.join(OUT, 'codes_12x.png'))
print('done', 'rows', len(RB)-1, 'cols', CB)
