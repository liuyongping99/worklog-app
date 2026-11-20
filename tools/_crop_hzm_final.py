# -*- coding: utf-8 -*-
"""按精确行边界（y=54 起，每行 19px）重裁 17 行左右列。"""
from pathlib import Path
from PIL import Image

SRC = r"C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-02-39-969Z-d0f75958.png"
OUT = Path(r"D:\WORKLOG-APP\tools\_crops_20261118_heizhenzhumian")
im = Image.open(SRC)
Y0, H = 54, 19
for i in range(17):
    a = Y0 + i * H
    b = a + H
    im.crop((185, a + 1, 790, b - 1)).resize(((790 - 185) * 5, (H - 2) * 5), Image.LANCZOS).save(
        OUT / ("ok%02d_left_5x.png" % (i + 1))
    )
    im.crop((790, a + 1, 1350, b - 1)).resize(((1350 - 790) * 5, (H - 2) * 5), Image.LANCZOS).save(
        OUT / ("ok%02d_right_5x.png" % (i + 1))
    )
# 整行组（6 行一组）
for g, (s, e) in enumerate(((1, 6), (7, 12), (13, 17)), 1):
    ya, yb = Y0 + (s - 1) * H, Y0 + e * H
    im.crop((185, ya, 1350, yb)).resize(((1350 - 185) * 3, (yb - ya) * 3), Image.LANCZOS).save(
        OUT / ("ok_g%d_full_3x.png" % g)
    )
print("done")
