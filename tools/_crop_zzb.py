from PIL import Image
import os

src = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-26T02-12-31-322Z-f62611e3.png'
out = r'D:\WORKLOG-APP\tools\_crops_zzb'
os.makedirs(out, exist_ok=True)
im = Image.open(src)

# 表格行 y 边界用投影找：x 300..1280 的暗像素
import numpy as np
g = np.array(im.convert('L'))
dark = (g[8:145, 300:1280] < 180).sum(axis=1)
boundaries = []
in_text = False
for y, v in enumerate(dark, 8):
    if v > 3 and not in_text:
        start = y
        in_text = True
    elif v <= 3 and in_text:
        boundaries.append((start, y))
        in_text = False
print('row bands:', boundaries)

# 整表放大
im.crop((130, 6, 1329, 145)).resize((2398, 278)).save(os.path.join(out, 'whole.png'))

# 列区间（依据截图表头）
cols = {
    'code': (133, 178),
    'name': (178, 235),
    'spec': (235, 358),
    'model': (358, 505),
    'unit': (505, 545),
    'barcode': (545, 605),
    'auxunit': (605, 675),
    'stock': (675, 735),
    'auxqty': (735, 810),
}
for nm, (x1, x2) in cols.items():
    c = im.crop((x1, 6, x2, 145))
    c.resize((c.width * 8, c.height * 8)).save(os.path.join(out, 'col_' + nm + '.png'))
print('done')
