# 弹力胶1.4 截图分块放大:36行,列边界由投影定死
from PIL import Image
SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-25T10-42-01-259Z-c2cf065c.png'
OUT = r'D:\WORKLOG-APP\tools\_crops_th14'
import os
os.makedirs(OUT, exist_ok=True)
im = Image.open(SRC).convert('RGB')
# 数据行 y 边界:第1行 32-52(20px),其后每行 19px
RB = [32] + [52 + 19*i for i in range(36)]
assert len(RB) == 37, len(RB)
# 列边界(左到右):行号|编号|全名|规格|型号|基本单位|条码|辅助单位|库存|辅助数量|售价
CB = [(166, 207), (207, 318), (318, 449), (449, 606), (606, 746),
      (746, 841), (841, 942), (942, 1043), (1043, 1166), (1166, 1267), (1267, 1328)]
GROUPS = {
    'c1': (0, 3),   # 行号/编号/全名
    'c2': (3, 5),   # 规格/型号
    'c3': (5, 8),   # 基本单位/条码/辅助单位
    'c4': (8, 11),  # 库存/辅助数量/售价
}
for g, (c0, c1) in GROUPS.items():
    x0 = CB[c0][0]; x1 = CB[c1-1][1]
    for gi in range(6):
        r0 = gi*6; r1 = min((gi+1)*6, 36)
        y0, y1 = RB[r0], RB[r1]
        crop = im.crop((x0, y0, x1, y1))
        crop.resize((crop.width*6, crop.height*6), Image.LANCZOS).save(
            os.path.join(OUT, '%s_g%d_6x.png' % (g, gi+1)))
        print('%s_g%d_6x.png rows %d-%d y=%d-%d' % (g, gi+1, r0+1, r1, y0, y1))
# 编号列单独 10x 全集
for gi in range(3):
    r0 = gi*12; r1 = min((gi+1)*12, 36)
    crop = im.crop((166, RB[r0], 318, RB[r1]))
    crop.resize((crop.width*10, crop.height*10), Image.LANCZOS).save(
        os.path.join(OUT, 'code_g%d_10x.png' % (gi+1)))
    print('code_g%d rows %d-%d' % (gi+1, r0+1, r1))
