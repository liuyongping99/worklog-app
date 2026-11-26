# -*- coding: utf-8 -*-
"""特规海绵 36 行：精确列组/行组 5x 放大 + 编号列 8x。"""
import os
from PIL import Image

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-21T08-24-52-496Z-28904312.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_tegui'
os.makedirs(OUT, exist_ok=True)
src = Image.open(SRC)

# 列边界来自投影：256/303/385/546/703/843/938/1039/1140/1263/1364/1425
XG = [(256, 546), (546, 843), (843, 1140), (1140, 1425)]
# 数据行 i: y = 38+19*(i-1) .. 38+19*i （共 36 行，末行底 722）
for gi in range(6):
    y0 = 38 + 19 * 6 * gi
    y1 = 38 + 19 * 6 * (gi + 1)
    for cj, (x0, x1) in enumerate(XG, 1):
        c = src.crop((x0, y0, x1, y1))
        c.resize((c.width * 5, c.height * 5), Image.LANCZOS).save(
            os.path.join(OUT, 'b_g%d_c%d.png' % (gi + 1, cj)))

c = src.crop((303, 38, 385, 722))
c.resize((c.width * 8, c.height * 8), Image.LANCZOS).save(
    os.path.join(OUT, 'codes_8x.png'))
print('BLOCKS ->', OUT)
