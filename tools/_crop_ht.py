# -*- coding: utf-8 -*-
"""HT 分类截图：按投影网格裁切分组放大图。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-25T04-17-43-470Z-474917ff.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_ht'
os.makedirs(OUT, exist_ok=True)

im = Image.open(SRC).convert('RGB')
RB = [32, 51, 70, 89, 108, 127]
CB = {'no': (157, 202), 'code': (202, 283), 'name': (283, 444),
      'spec': (444, 601), 'model': (601, 741), 'unit': (741, 836),
      'barcode': (836, 937), 'auxunit': (937, 1038), 'stock': (1038, 1161),
      'auxqty': (1161, 1262), 'price': (1262, 1324)}

def save(box, name, scale=8):
    c = im.crop(box)
    c.resize((c.width * scale, c.height * scale), Image.LANCZOS).save(os.path.join(OUT, name))
    print(name, box)

for r in range(1, 6):
    save((157, RB[r-1], 1325, RB[r]), 'row%02d_4x.png' % r, 4)

groups = {
    'c1': ('no', 'code', 'name'),
    'c2': ('spec', 'model'),
    'c3': ('unit', 'barcode', 'auxunit'),
    'c4': ('stock', 'auxqty', 'price'),
}
for g, cols in groups.items():
    x0 = CB[cols[0]][0]; x1 = CB[cols[-1]][1]
    save((x0, RB[0], x1, RB[-1]), g + '_all_8x.png', 8)

for col in ('code', 'name', 'spec', 'model', 'auxunit', 'stock', 'auxqty'):
    save((CB[col][0], RB[0], CB[col][1], RB[-1]), col + '_12x.png', 12)
print('done')
