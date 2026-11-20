# -*- coding: utf-8 -*-
"""双面胶「第37行」补录核查：用本截图内部点阵模板 OCR 37 行商品编号，
再与 worklog.db 的 category_id=47 做集合差，给出唯一缺口的硬证据。

截图坐标（相对上一批 36 行截图整体左移 27px、上移 24px）：
  编号列 x=185..267，字符起点 188，等宽 6px；
  行号 n 的 y = 6+19*(n-1) .. 6+19*n（行号1 被表头遮挡，实际可见 2..37）。
模板全部取自本截图：行6=031101 提供 0/3/1，行7..14 末位提供 2..9。
"""
import sqlite3
from PIL import Image
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T07-34-20-265Z-4bcf263f.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
X0 = 188
W = 6


def yrange(n):
    y0 = 6 + 19 * (n - 1)
    return (y0 + 2, y0 + 19 - 2)


def glyph(n, j, x0=X0):
    y0, y1 = yrange(n)
    t = INK[y0:y1, x0 + W * j:x0 + W * (j + 1)]
    ys, xs = np.where(t)
    if len(xs) == 0:
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None:
        return 1.0 if A is B else 0.0
    if A.shape != B.shape:
        return 0.0
    return 2 * (A & B).sum() / (A.sum() + B.sum())


T = {'0': glyph(6, 0), '3': glyph(6, 1), '1': glyph(6, 2)}
for d in range(2, 10):
    T[str(d)] = glyph(6 + d - 1, 5)   # 行 7..14 末位 = 2..9
print('=== 模板形状 ===')
for k in sorted(T):
    print('  %r %s' % (k, T[k].shape if T[k] is not None else None))


def ocr(n, maxj=6, x0=X0, templates=None):
    out, low = [], []
    ts = templates or T
    for j in range(maxj):
        g = glyph(n, j, x0)
        if g is None:
            out.append(' ')
            continue
        score, ch = max(((dice(g, t), c) for c, t in ts.items()), key=lambda x: x[0])
        if score < 0.80:
            out.append('?')
            low.append((j, round(score, 3), ch, g.shape))
        else:
            out.append(ch)
    return ''.join(out).rstrip(), low


print('\n=== 37 行编号 OCR ===')
screen = {}
bad = []
for n in range(1, 38):
    s, low = ocr(n)
    screen[n] = s
    expect = '0311%02d' % (n - 5) if n >= 6 else '表头/高粘行'
    print('  行%2d  OCR=%-8r  low=%s' % (n, s, low if low else ''))
    if n >= 6 and (s != '0311%02d' % (n - 5) or low):
        bad.append((n, s))
print('  n>=6 且与 0311(n-5) 不符的行 =', bad)

con = sqlite3.connect('worklog.db')
db = [r[0] for r in con.execute(
    "SELECT product_code FROM product WHERE category_id=47 ORDER BY product_code")]
print('\n=== 行5 规格 OCR（10mmB0，末字符须为数字 0）===')
X_SPEC = 431
TS = dict(T)
TS['m'] = glyph(6, 1, X_SPEC)      # 行6 规格 '3mmB0' 第1格
TS['B'] = glyph(6, 3, X_SPEC)      # 行6 规格 第3格
for n in (2, 3, 4, 5, 6, 37):
    s, low = ocr(n, 8, X_SPEC, TS)
    print('  行%2d 规格 OCR=%-10r low=%s' % (n, s, low if low else ''))
print('  spec 末字符 vs 编号首位 0 dice =', dice(glyph(5, 5, X_SPEC), glyph(5, 0)))

print('\n=== 集合差 ===')
print('  DB cat47 =', len(db), db)
sc = [v for v in screen.values() if v and '?' not in v and len(v) == 6]
print('  截图 OCR 有效编号 =', len(sc), sorted(sc))
print('  截图有 / DB 无 =', sorted(set(sc) - set(db)))
print('  DB 有 / 截图无 =', sorted(set(db) - set(sc)))
print('  行37 OCR =', screen.get(37))
r = con.execute("SELECT product_id,product_code,product_name,specification,model,base_unit,"
                "barcode,aux_unit,stock_quantity,aux_quantity,status FROM product "
                "WHERE product_code='031132'").fetchone()
print('\n=== 行37 对应库内记录（031132）===')
print(' ', r)
print('  031137 在库条数 =', con.execute(
    "SELECT COUNT(*) FROM product WHERE product_code='031137'").fetchone()[0])
