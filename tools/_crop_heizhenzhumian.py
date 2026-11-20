# -*- coding: utf-8 -*-
"""分块放大截图：行组 × 列块，3x LANCZOS。"""
from pathlib import Path
from PIL import Image

SRC = r"C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T11-02-39-969Z-d0f75958.png"
OUT = Path(r"D:\WORKLOG-APP\tools\_crops_20261118_heizhenzhumian")
OUT.mkdir(parents=True, exist_ok=True)
im = Image.open(SRC)

# 表格区域：x 185..1350, y 20..465；17 行数据从 y≈50 开始，每行约 24px
# 列边界（依据截图目测）
COL = {
    "no":     (185, 232),
    "code":   (232, 312),
    "name":   (312, 402),
    "spec":   (402, 580),
    "model":  (580, 780),
    "baseu":  (780, 848),
    "basec":  (848, 955),
    "auxu":   (955, 1082),
    "stock":  (1082, 1180),
    "auxq":   (1180, 1282),
    "price":  (1282, 1350),
}
ROW_GROUPS = {
    "r01_06": (48, 196),
    "r07_12": (196, 340),
    "r13_17": (340, 465),
}

for rname, (y0, y1) in ROW_GROUPS.items():
    # 整行组全宽
    crop = im.crop((185, y0, 1350, y1))
    crop.resize((crop.width * 3, crop.height * 3), Image.LANCZOS).save(
        OUT / ("%s_full_3x.png" % rname)
    )
    # 左块：编号/品名/规格/型号
    crop = im.crop((185, y0, 780, y1))
    crop.resize((crop.width * 4, crop.height * 4), Image.LANCZOS).save(
        OUT / ("%s_left_4x.png" % rname)
    )
    # 右块：单位/码数/库存/辅助数量
    crop = im.crop((780, y0, 1350, y1))
    crop.resize((crop.width * 4, crop.height * 4), Image.LANCZOS).save(
        OUT / ("%s_right_4x.png" % rname)
    )

# 单独列：编号 8x、规格 6x、型号 6x、库存/辅助数量 8x
for cname in ("code", "name", "spec", "model", "stock", "auxq"):
    x0, x1 = COL[cname]
    crop = im.crop((x0, 48, x1, 465))
    scale = 8 if cname in ("code", "stock", "auxq") else 6
    crop.resize((crop.width * scale, crop.height * scale), Image.LANCZOS).save(
        OUT / ("col_%s_%dx.png" % (cname, scale))
    )

print("OUT:", OUT)
for p in sorted(OUT.iterdir()):
    print(" ", p.name, Image.open(p).size)
