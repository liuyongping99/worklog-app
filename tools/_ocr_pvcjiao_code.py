# -*- coding: utf-8 -*-
"""PVC胶片(0603) 编号列点阵 OCR：用行内数字互证 + 同截图模板定死 27 行编号。"""
from PIL import Image
import numpy as np

P = r'C:\Users\Administrator\.workbuddy\clipboard-images\clipboard-2026-11-17T13-02-16-548Z-97bb434d.png'
a = np.array(Image.open(P).convert('RGB')).astype(int)
INK = (a[:, :, 0] < 120) & (a[:, :, 1] < 120) & (a[:, :, 2] < 175)
Y = [15] + [34 + 19 * i for i in range(28)]
# 编号列 6 位等宽 6px，起点 x=205
X0, STEP, N = 205, 6, 6

def cell(row, col):
    x = X0 + col * STEP
    sub = INK[Y[row] + 1:Y[row + 1] - 1, x:x + STEP]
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

# 视觉读取已确定的行作为模板源（覆盖 0-9），再逐格 OCR 校验全列自洽
seed = {
    2: '060302', 4: '060304', 5: '060305', 7: '060307',
    8: '060308', 9: '060309', 10: '060310', 15: '060326',
}
T = {}
for r, s in seed.items():
    for j, ch in enumerate(s):
        T.setdefault(ch, []).append(cell(r, j))

def classify(g):
    scores = []
    for ch, temps in T.items():
        sc = max(dice(g, t) for t in temps)
        scores.append((sc, ch))
    scores.sort(reverse=True)
    return scores

print('=== 模板字符 ===')
for ch, ts in sorted(T.items()):
    print(' ', ch, [(t.shape, int(t.sum())) for t in ts])
print('=== 全列编号 OCR（逐格模板 + 行内一致性）===')
for r in range(1, 28):
    seq = []
    conf = []
    for j in range(N):
        g = cell(r, j)
        sc = classify(g)
        seq.append(sc[0][1] if sc else '?')
        conf.append('%s:%.2f' % (sc[0][1], sc[0][0]) if sc else '?:0')
    print('  row%02d = %s  [%s]' % (r, ''.join(seq), ' '.join(conf)))
