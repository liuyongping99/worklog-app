# -*- coding: utf-8 -*-
"""白胶(2行)截图：逐格拼接 + 关键单格特写"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T04-15-21-546Z-b3afff33.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261116_baijiao'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
W, H = im.size

# 实测网格：水平线 3 / 36 / 55 / 74（表头 + 2 行，19px/行）
# 垂直线 155 / 200 / 282 / 443 / 600 / 717 / 812 / 913 / 1014 / 1137 / 1238 / 1299
BANDS = [(36, 55), (55, 74)]
HEAD = (3, 36)
VLINES = [155, 200, 282, 443, 600, 717, 812, 913, 1014, 1137, 1238, 1299, W]


def save(name, img, scale):
    big = img.resize((img.width * scale, img.height * scale), Image.Resampling.LANCZOS)
    big.save(os.path.join(OUT, name))
    print(name, big.size)


def joined(name, col_pairs, scale):
    """按列拼接（含表头），列之间留白 10px"""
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
# 树形（下半部分）
save('tree_12x.png', im.crop((0, 170, 160, H)), 12)

# A: 行号｜编号｜品名｜规格｜型号
joined('A_left_all_10x.png', [(155, 200), (200, 282), (282, 443), (443, 600), (600, 717)], 10)
# B: 行号｜编号｜辅助单位｜库存数量｜辅助数量
joined('B_qty_all_14x.png', [(155, 200), (200, 282), (1014, 1137), (1137, 1238), (1238, 1299)], 14)
# C: 行号｜编号｜型号｜基本单位｜基本条码｜辅助单位
joined('C_units_all_14x.png', [(155, 200), (200, 282), (600, 717), (717, 812), (812, 913), (913, 1014)], 14)
# E: 行号｜编号｜预设售价
joined('E_price_all_10x.png', [(155, 200), (200, 282), (1238, 1299)], 10)

# 单格特写
for tag, box, scale in [
    ('V01_code_30x', (200, 36, 282, 55), 30),
    ('V02_code_30x', (200, 55, 282, 74), 30),
    ('V01_name_30x', (282, 36, 443, 55), 30),
    ('V01_spec_30x', (443, 36, 600, 55), 30),
    ('V02_spec_30x', (443, 55, 600, 74), 30),
    ('V01_aux_30x', (913, 36, 1014, 55), 30),
    ('V02_aux_30x', (913, 55, 1014, 74), 30),
    ('V01_auxqty_30x', (1238, 36, 1299, 55), 30),
    ('V02_stock_30x', (1137, 55, 1238, 74), 30),
    ('V02_auxqty_30x', (1238, 55, 1299, 74), 30),
]:
    save(tag + '.png', im.crop(box), scale)

# 表尾（第2行下方是否有第3行）
save('Z_bottom_12x.png', im.crop((155, 74, W, 160)), 12)
save('Z_row3_left_30x.png', im.crop((155, 74, 600, 112)), 30)
print('DONE')
