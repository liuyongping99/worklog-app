# -*- coding: utf-8 -*-
"""TK 分类截图：按投影网格裁切分组放大图。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-25T03-14-32-922Z-724291b1.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_tk'
os.makedirs(OUT, exist_ok=True)

im = Image.open(SRC).convert('RGB')
# 数据行 1..5，行边界
RB = [32, 51, 70, 89, 108, 127]
# 列边界（左起）
# 行号 164-209 | 编号 209-291 | 全名 291-452 | 规格 452-609 | 型号 609-749
# 基本单位 749-844 | 条码 844-945 | 辅助单位 945-1046 | 库存 1046-1169
# 辅助销量 1169-1270 | 售价 1270-1331
CB = {'no': (160, 209), 'code': (209, 291), 'name': (291, 452),
      'spec': (452, 609), 'model': (609, 749), 'unit': (749, 844),
      'barcode': (844, 945), 'auxunit': (945, 1046), 'stock': (1046, 1169),
      'auxqty': (1169, 1270), 'price': (1270, 1331)}

def save(box, name, scale=8):
    c = im.crop(box)
    c.resize((c.width * scale, c.height * scale), Image.LANCZOS).save(os.path.join(OUT, name))
    print(name, box)

# 整行图
for r in range(1, 6):
    save((160, RB[r-1], 1334, RB[r]), 'row%02d_4x.png' % r, 4)

# 分组列图（全 5 行）
groups = {
    'c1': ('no', 'code', 'name'),
    'c2': ('spec', 'model'),
    'c3': ('unit', 'barcode', 'auxunit'),
    'c4': ('stock', 'auxqty', 'price'),
}
for g, cols in groups.items():
    x0 = CB[cols[0]][0]; x1 = CB[cols[-1]][1]
    save((x0, RB[0], x1, RB[-1]), g + '_all_8x.png', 8)

# 单列特写
for col in ('code', 'name', 'spec', 'model', 'auxunit', 'stock', 'auxqty'):
    save((CB[col][0], RB[0], CB[col][1], RB[-1]), col + '_12x.png', 12)

print('done')
