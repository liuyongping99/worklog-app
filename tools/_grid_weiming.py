# -*- coding: utf-8 -*-
"""伟明(2行)截图：逐格拼接 + 关键单格特写"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T05-01-07-988Z-d586d8a4.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261116_weiming'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
W, H = im.size

# 实测网格：水平线 3 / 36 / 55 / 74（表头 + 2 行，19px/行）
# 垂直线 161/165, 206/207, 288, 449, 606, 723, 818, 919, 1020, 1143, 1244, 1305
BANDS = [(36, 55), (55, 74)]
HEAD = (3, 36)


def save(name, img, scale):
    big = img.resize((img.width * scale, img.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name))
    print(name, big.size)


def joined(name, col_pairs, scale):
    parts = []
    for x0, x1 in col_pairs:
        parts.append(im.crop((x0, HEAD[0], x1, BANDS[-1][1])))
    gap = 10
    tw = sum(p.width for p in parts) + gap * (len(parts) - 1)
    cv = Image.new('RGB', (tw, BANDS[-1][1] - HEAD[0]), 'white')
    x = 0
    for p in parts:
        cv.paste(p, (x, 0))
        x += p.width + gap
    save(name, cv, scale)


save('Z_full_2x.png', im, 2)
save('tree_12x.png', im.crop((0, 190, 170, 340)), 12)

# A: 行号｜编号｜品名｜规格｜型号
joined('A_left_all_10x.png', [(161, 206), (206, 288), (288, 449), (449, 606), (606, 723)], 10)
# B: 行号｜编号｜库存数量｜辅助数量｜售价
joined('B_qty_all_14x.png', [(161, 206), (206, 288), (1020, 1143), (1143, 1244), (1244, 1305)], 14)
# C: 行号｜编号｜型号｜基本单位｜基本条码｜辅助单位
joined('C_units_all_14x.png', [(161, 206), (206, 288), (606, 723), (723, 818), (818, 919), (919, 1020)], 14)
# E: 行号｜编号｜预设售价
joined('E_price_all_10x.png', [(161, 206), (206, 288), (1244, 1305)], 10)

# 单格特写
for tag, box, scale in [
    ('V01_code_30x', (206, 36, 288, 55), 30),
    ('V02_code_30x', (206, 55, 288, 74), 30),
    ('V01_name_30x', (288, 36, 449, 55), 30),
    ('V01_spec_30x', (449, 36, 606, 55), 30),
    ('V02_spec_30x', (449, 55, 606, 74), 30),
    ('V01_model_30x', (606, 36, 723, 55), 30),
    ('V02_model_30x', (606, 55, 723, 74), 30),
    ('V01_base_30x', (723, 36, 818, 55), 30),
    ('V01_barcode_30x', (818, 36, 919, 55), 30),
    ('V01_aux_30x', (919, 36, 1020, 55), 30),
    ('V02_aux_30x', (919, 55, 1020, 74), 30),
    ('V01_stock_30x', (1020, 36, 1143, 55), 30),
    ('V01_auxqty_30x', (1143, 36, 1244, 55), 30),
    ('V02_stock_30x', (1020, 55, 1143, 74), 30),
    ('V02_auxqty_30x', (1143, 55, 1244, 74), 30),
]:
    save(tag + '.png', im.crop(box), scale)

# 表尾（第2行下方是否有第3行）
save('Z_bottom_12x.png', im.crop((161, 74, W, 160)), 12)
save('Z_row3_left_30x.png', im.crop((161, 74, 606, 112)), 30)
print('DONE')
