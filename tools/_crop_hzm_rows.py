# -*- coding: utf-8 -*-
"""重裁：覆盖完整 17 行（y 从 20 起），行高约 24px。"""
from pathlib import Path
from PIL import Image

SRC = r"C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-02-39-969Z-d0f75958.png"
OUT = Path(r"D:\WORKLOG-APP\tools\_crops_20261118_heizhenzhumian")
im = Image.open(SRC)

# 精确按行裁：表头 y≈20-42，数据行1 y≈42-66，每行约 24px，17 行到 y≈450
for i in range(17):
    y0 = 42 + i * 24
    y1 = y0 + 24
    crop = im.crop((185, y0, 1350, y1))
    crop.resize((crop.width * 3, crop.height * 3), Image.LANCZOS).save(
        OUT / ("row%02d_full_3x.png" % (i + 1))
    )
    crop = im.crop((185, y0, 790, y1))
    crop.resize((crop.width * 5, crop.height * 5), Image.LANCZOS).save(
        OUT / ("row%02d_left_5x.png" % (i + 1))
    )
    crop = im.crop((790, y0, 1350, y1))
    crop.resize((crop.width * 5, crop.height * 5), Image.LANCZOS).save(
        OUT / ("row%02d_right_5x.png" % (i + 1))
    )

# 行组左/右
GROUPS = ((1, 6), (7, 12), (13, 17))
for a, bb in GROUPS:
    y0 = 42 + (a - 1) * 24
    y1 = 42 + bb * 24
    im.crop((185, y0, 790, y1)).resize(((790 - 185) * 4, (y1 - y0) * 4), Image.LANCZOS).save(
        OUT / ("g%02d_%02d_left_4x.png" % (a, bb))
    )
    im.crop((790, y0, 1350, y1)).resize(((1350 - 790) * 4, (y1 - y0) * 4), Image.LANCZOS).save(
        OUT / ("g%02d_%02d_right_4x.png" % (a, bb))
    )
print("done", len(list(OUT.iterdir())))
