from PIL import Image

src = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-25T10-53-19-279Z-ffb7f40a.png'
out_dir = r'D:\WORKLOG-APP\tools\_crops_cj'
import os
os.makedirs(out_dir, exist_ok=True)
im = Image.open(src)

# full table area enlarged
im.crop((220, 8, 1394, 140)).resize((2348, 264)).save(os.path.join(out_dir, 'table_full.png'))

# columns by x ranges, rows y per line ~15px starting row1 y~40
cols = {
    'code': (248, 310),
    'name': (310, 386),
    'spec': (386, 510),
    'model': (510, 685),
    'baseunit': (685, 725),
    'basecode': (725, 788),
    'auxunit': (788, 830),
    'auxcode': (830, 895),
    'stock': (895, 975),
    'auxqty': (975, 1055),
}
for name, (x1, x2) in cols.items():
    c = im.crop((x1, 8, x2, 140))
    c.resize((c.width*5, c.height*5)).save(os.path.join(out_dir, f'col_{name}.png'))
print('done')
