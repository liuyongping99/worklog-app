# -*- coding: utf-8 -*-
"""防霉片节点 2 行商品清单（截图识读）+ 算术自检。

列映射（表头顺序）：序号|商品编号|商品全名|规格|型号|基本单位|基本条码|辅助单位|库存数量|辅助数量|预设售价1
- 规格与型号同值：'绿色 无胶' / '蓝色 无胶'，中间一个半角空格（按图原样保留）
- 基本条码列全空；基本单位=包，辅助单位=1包
- 库存/辅助数量：行1 3/3包，行2 1/1包
"""
import re

# (行, 编号, 品名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
ROWS = [
    (1, "040201", "防霉片", "绿色 无胶", "绿色 无胶", "包", "1包", 3, "3包"),
    (2, "040202", "防霉片", "蓝色 无胶", "蓝色 无胶", "包", "1包", 1, "1包"),
]


def parse_aux_qty(aux):
    """辅助数量 -> 包数，形如 '3包' / '1包'。"""
    if not aux:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)包$", aux)
    return float(m.group(1)) if m else ("FAIL", aux)


print("=" * 92)
print("行 编号     品名   规格       型号       基本单位 辅助单位 库存 辅助数量")
print("=" * 92)
for r in ROWS:
    print("%-2d %-7s %-6s %-10s %-10s %-4s %-4s %-4s %s" % (
        r[0], r[1], r[2], r[3], r[4], r[5], r[6],
        r[7] if r[7] is not None else "NULL", r[8] or "NULL"))
print("=" * 92)
print("ROWS:", len(ROWS))
codes = [r[1] for r in ROWS]
print("UNIQUE CODES:", len(set(codes)))
print("CODE SET:", sorted(codes))
print("FW BRACKET:", all("（" not in x and "）" not in x
                         for r in ROWS for x in (r[2], r[3], r[4])))
qerr = []
for r in ROWS:
    stock, auxq = r[7], parse_aux_qty(r[8])
    if stock is None or auxq is None or float(stock) != auxq:
        qerr.append((r[0], stock, auxq))
print("QTY CONSISTENCY ERRORS:", qerr)
print("SPACE OK:", all(x.count(" ") == 1 and "\u3000" not in x
                       for r in ROWS for x in (r[3], r[4])))
print("AUX UNIT ERRORS:", [r[0] for r in ROWS if r[6] != "1包"])
