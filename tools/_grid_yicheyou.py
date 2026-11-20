# -*- coding: utf-8 -*-
"""衣车油(3行)截图：逐格拼接 + 关键单格特写"""
from PIL import Image
import os

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T05-14-47-364Z-17512b24.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_20261116_yicheyou'
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
W, H = im.size

# 实测网格：水平线 8(表头顶) / 31 / 50 / 69 / 88（表头 + 3 行，19px/行）
# 垂直线 156/160, 202, 283, 444, 601, 718, 813, 914, 1015, 1138, 1239, 1300
BANDS = [(31, 50), (50, 69), (69, 88)]
HEAD = (8, 31)

# 列边界
C_ROWNO = (156, 202)
C_CODE = (202, 283)
C_NAME = (283, 444)
C_SPEC = (444, 601)
C_MODEL = (601, 718)
C_BASE = (718, 813)
C_BARCODE = (813, 914)
C_AUX = (914, 1015)
C_STOCK = (1015, 1138)
C_AUXQTY = (1138, 1239)
C_PRICE = (1239, 1300)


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
save('Z_head_8x.png', im.crop((150, 0, W, 40)), 8)

# A: 行号｜编号｜品名｜规格｜型号
joined('A_left_all_10x.png', [C_ROWNO, C_CODE, C_NAME, C_SPEC, C_MODEL], 10)
# B: 行号｜编号｜库存数量｜辅助数量｜售价
joined('B_qty_all_14x.png', [C_ROWNO, C_CODE, C_STOCK, C_AUXQTY, C_PRICE], 14)
# C: 行号｜编号｜型号｜基本单位｜基本条码｜辅助单位
joined('C_units_all_14x.png', [C_ROWNO, C_CODE, C_MODEL, C_BASE, C_BARCODE, C_AUX], 14)
# E: 行号｜编号｜预设售价
joined('E_price_all_10x.png', [C_ROWNO, C_CODE, C_PRICE], 10)

# 单格特写：3 行 × 关键列
for i, (y0, y1) in enumerate(BANDS, 1):
    for tag, (x0, x1), scale in [
        ('code', C_CODE, 30),
        ('name', C_NAME, 30),
        ('spec', C_SPEC, 30),
        ('model', C_MODEL, 30),
        ('base', C_BASE, 30),
        ('barcode', C_BARCODE, 30),
        ('aux', C_AUX, 30),
        ('stock', C_STOCK, 30),
        ('auxqty', C_AUXQTY, 30),
        ('price', C_PRICE, 30),
    ]:
        save('V%02d_%s_30x.png' % (i, tag), im.crop((x0, y0, x1, y1)), scale)

# 表尾（第3行下方是否有第4行）
save('Z_bottom_12x.png', im.crop((150, 88, W, 170)), 12)
save('Z_row4_left_30x.png', im.crop((150, 88, 601, 126)), 30)
print('DONE')
