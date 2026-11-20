# -*- coding: utf-8 -*-
"""特殊用途胶 4 行：同截图点阵模板 + simsun 单字符渲染，定死易错 ASCII。

截图 1331x490；表格与牛皮胶同模板，整体左移 17px。
列线 x = 154/199/281/442/599/739/834/935/1036/1159/1260/1321
行线 y = 15/34/53/72/91/110（表头 15..34；数据行 1..4）
等宽 ASCII 6px、汉字 12px；墨迹判据 R<120 & G<120 & B<175（蓝底高亮不误判）。
"""
from PIL import Image, ImageDraw, ImageFont
import numpy as np

SRC = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-16T10-14-01-514Z-8dbb0fd7.png'
a = np.array(Image.open(SRC).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
W = 6
FONT = ImageFont.truetype(r'C:\Windows\Fonts\simsun.ttc', 12)


def yr(i):
    return (15 + 19 * i + 1, 15 + 19 * (i + 1) - 1)


def glyph(i, j, x0, w=W):
    y0, y1 = yr(i)
    t = INK[y0:y1, x0 + w * j:x0 + w * (j + 1)]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def piece(i, x0, w):
    y0, y1 = yr(i)
    t = INK[y0:y1, x0:x0 + w]
    ys, xs = np.where(t)
    if not len(xs):
        return None
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def dice(A, B):
    if A is None or B is None:
        return 0.0
    if A.shape == B.shape:
        return 2 * (A & B).sum() / (A.sum() + B.sum())
    # 带平移比对：把小图在大图里滑动取最大 dice
    if A.shape[0] > B.shape[0] or A.shape[1] > B.shape[1]:
        A, B = B, A
    h, w = A.shape
    H, Wd = B.shape
    best = 0.0
    for dy in range(H - h + 1):
        for dx in range(Wd - w + 1):
            sub = B[dy:dy + h, dx:dx + w]
            d = 2 * (A & sub).sum() / (A.sum() + sub.sum())
            best = max(best, d)
    return best


def rend(ch):
    im = Image.new('L', (40, 24), 0)
    ImageDraw.Draw(im).text((0, 0), ch, font=FONT, fill=255)
    ar = np.array(im) > 110
    ys, xs = np.where(ar)
    return ar[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


CAND = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'
R = {c: rend(c) for c in CAND}

# ---- 1. 同截图编号列模板（行1 031901 / 行2 031902 / 行3 031904 / 行4 031903）----
print('=== 编号列逐格：simsun 单字符渲染 top3 ===')
CODES = []
for i in range(1, 5):
    out = ''
    for j in range(6):
        g = glyph(i, j, 203)
        top = sorted(((round(dice(g, R[c]), 4), c) for c in CAND), reverse=True)[:3]
        out += top[0][1]
        print('  行%d 第%d格 shape=%-9s top=%s' % (i, j + 1, str(g.shape if g is not None else None), top))
    CODES.append(out)
    print('  行%d OCR = %s' % (i, out))
print('  编号清单 =', CODES)

# ---- 2. 用编号列自身做模板（0/1/2/3/4/9），交叉验证 ----
T = {}
for c, i, j in [('0', 1, 0), ('3', 1, 1), ('1', 1, 2), ('9', 1, 3),
                ('2', 2, 5), ('4', 3, 5)]:
    T[c] = glyph(i, j, 203)
print('\n=== 同截图模板形状 ===')
for c, t in T.items():
    print('  %s %s ink=%d' % (c, t.shape, t.sum()))
print('=== 编号列 24 格用同截图模板 OCR ===')
for i in range(1, 5):
    s = ''
    for j in range(6):
        g = glyph(i, j, 203)
        c, _ = max(((c, dice(g, t)) for c, t in T.items()), key=lambda x: x[1])
        s += c
    print('  行%d = %s' % (i, s))

# ---- 3. 易错 ASCII 串逐格判定 ----
CASES = [
    ('行1 规格 多正868HK', 1, 445, [12, 12, 6, 6, 6, 6, 6]),
    ('行2 规格 一哥??水', 2, 445, [12, 12, 6, 6, 12]),
    ('行3 规格 20kg', 3, 445, [6, 6, 6, 6]),
    ('行4 规格 15kg', 4, 446, [6, 6, 6, 6]),
    ('行1 品名 PU胶', 1, 284, [6, 6, 12]),
    ('行4 品名 多正488H', 4, 284, [12, 12, 6, 6, 6, 6]),
    ('行2 型号 3kg', 2, 602, [6, 6, 6]),
    ('行4 型号 五金贴??专用胶', 4, 602, [12, 12, 12, 6, 6, 12, 12, 12]),
    ('行1 库存数量 2', 1, 1039, [6]),
    ('行1 辅助数量 2桶', 1, 1162, [6, 12]),
    ('行1 辅助单位 1桶', 1, 939, [6, 12]),
    ('行1 基本单位 桶', 1, 742, [12]),
]
print('\n=== 易错串：ASCII 格逐字符 top3（汉字格只报 ink 数） ===')
for title, i, x0, widths in CASES:
    print('--- %s (x0=%d) ---' % (title, x0))
    x = x0
    for w in widths:
        g = piece(i, x, w)
        if g is None:
            print('  x=%-4d w=%-3d EMPTY' % (x, w))
        elif w == 6:
            top = sorted(((round(dice(g, R[c]), 4), c) for c in CAND), reverse=True)[:3]
            print('  x=%-4d w=6   shape=%-9s ink=%-3d top=%s' % (x, str(g.shape), g.sum(), top))
        else:
            print('  x=%-4d w=%-3d HAN shape=%-9s ink=%d' % (x, w, str(g.shape), g.sum()))
        x += w
    print('  end x =', x)

# ---- 4. 关键候选整串重建（含 1px 平移容差） ----
print('\n=== 整串重建候选比对（把候选渲染成整串后与截图墨迹带比对） ===')
def rebuild(s, x0, i, total_w):
    im = Image.new('L', (200, 24), 0)
    ImageDraw.Draw(im).text((0, 0), s, font=FONT, fill=255)
    ar = np.array(im) > 110
    ys, xs = np.where(ar)
    rr = ar[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return rr

def band(i, x0, w):
    y0, y1 = yr(i)
    t = INK[y0:y1, x0:x0 + w]
    ys, xs = np.where(t)
    return t[ys.min():ys.max() + 1, xs.min():xs.max() + 1]

TESTS = [
    ('行1规格', 1, 445, 54, ['多正868HK', '多正968HK', '多正988HK', '多正86BHK', '多正B68HK']),
    ('行4品名', 4, 284, 48, ['多正488H', '多正458H', '多正498H', '多正4B8H']),
    ('行2规格', 2, 445, 48, ['一哥PP水', '一哥JP水', '一哥7P水', '一哥BP水', '一哥P水']),
    ('行4型号', 4, 602, 84, ['五金贴PV专用胶', '五金贴PU专用胶', '五金帖PV专用胶', '五金贴PY专用胶']),
]
for title, i, x0, w, cands in TESTS:
    b = band(i, x0, w)
    print('--- %s 截图 band shape=%s ink=%d ---' % (title, b.shape, b.sum()))
    for s in cands:
        rr = rebuild(s, x0, i, w)
        print('   %-16s render=%-10s ink=%-4d dice=%.4f' % (s, str(rr.shape), rr.sum(), dice(b, rr)))
