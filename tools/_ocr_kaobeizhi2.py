# -*- coding: utf-8 -*-
"""拷贝纸完整逐格 OCR：规格/型号/库存/辅助数量每一位 + 关键字形互证。"""
from PIL import Image
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-18T05-02-40-891Z-e1f586f1.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 2] < 200) & (a[:, :, 0] < 120) & (a[:, :, 1] < 140)
Y = [17, 37] + [56 + 19 * i for i in range(15)] + [322]


def glyph(x0, x1, r):
    sub = INK[Y[r] + 1:Y[r + 1] - 1, x0:x1]
    ys, xs = np.where(sub)
    if not len(xs):
        return None
    return sub[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None:
        return 0.0
    if A.shape == B.shape:
        return 2 * (A & B).sum() / (A.sum() + B.sum())
    if A.shape[0] > B.shape[0] or A.shape[1] > B.shape[1]:
        A, B = B, A
    h, w = A.shape
    H, W = B.shape
    best = 0.0
    for dy in range(H - h + 1):
        for dx in range(W - w + 1):
            s = B[dy:dy + h, dx:dx + w]
            best = max(best, 2 * (A & s).sum() / (A.sum() + s.sum()))
    return best


# 数字模板（来自编号列，已知 15 行编号 010701..010715）
CODE = ['0107%02d' % i for i in range(1, 16)]
xs_code = [222 + 6 * j for j in range(6)]
T = {}
for i, s in enumerate(CODE, start=1):
    for j, ch in enumerate(s):
        g = glyph(xs_code[j], xs_code[j] + 6, i)
        if g is not None:
            T.setdefault(ch, []).append(g)


def cls(g, threshold=0.98):
    if g is None:
        return '.', 0.0
    scores = sorted(((max(dice(g, t) for t in ts), ch) for ch, ts in T.items()), reverse=True)
    if scores[0][0] >= threshold:
        return scores[0][1], scores[0][0]
    return '?', scores[0][0]


def ocr_col(x0, step, maxj, rows):
    """逐行逐格输出 (字符, dice)，? 表示非数字格。"""
    out = {}
    for r in rows:
        cells = []
        for j in range(maxj):
            g = glyph(x0 + step * j, x0 + step * (j + 1), r)
            ch, sc = cls(g)
            cells.append((ch, sc, g))
        out[r] = cells
    return out


print('=== SPEC 规格列逐格 (x464, step6) ===')
spec = ocr_col(464, 6, 20, range(1, 16))
for r in range(1, 16):
    s = ''.join(c[0] for c in spec[r])
    low = [(j, c[1], c[0]) for j, c in enumerate(spec[r]) if c[0] == '?' and c[1] > 0.7]
    print('  r%02d %-22s near-miss=%s' % (r, s, low[:6]))

print('\n=== MODEL 型号列逐格 (x621, step6) ===')
model = ocr_col(621, 6, 22, range(1, 16))
for r in range(1, 16):
    s = ''.join(c[0] for c in model[r])
    print('  r%02d %s' % (r, s))

print('\n=== STOCK 库存列逐格 (x1058, step6) ===')
stock = ocr_col(1058, 6, 8, range(1, 16))
for r in range(1, 16):
    cells = stock[r]
    s = ''.join(c[0] for c in cells)
    print('  r%02d %-10s' % (r, s))

print('\n=== AUXQ 辅助数量列逐格 (x1181, step6) ===')
auxq = ocr_col(1181, 6, 10, range(1, 16))
for r in range(1, 16):
    cells = auxq[r]
    s = ''.join(c[0] for c in cells)
    print('  r%02d %-10s' % (r, s))

# 小数点定位：单点墨迹（宽<=2）在库存行3
print('\n=== STOCK r3 全格详细（小数点定位）===')
for j, (ch, sc, g) in enumerate(stock[3]):
    print('  j%d ch=%s dice=%.4f shape=%s ink=%d' % (
        j, ch, sc, g.shape if g is not None else None, g.sum() if g is not None else 0))
