# -*- coding: utf-8 -*-
"""防潮珠节点 7 行商品清单（截图识读）+ 算术自检。

列映射（表头顺序）：序号|商品编号|商品全名|规格|型号|基本单位|基本条码|辅助单位|库存数量|辅助数量|预设售价1
- 型号列、基本条码列全空；辅助单位列写 1件 / 1件=5000包 / 1件=4000包 / 1件=10000包
- 库存/辅助数量仅行1(25/25件)、行2(1/1件)有值，其余按图留空写 NULL
- 括号无；空格按图原样（本批规格品名均无可辨空格）
"""
import re

# (行, 编号, 品名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
ROWS = [
    (1, "040101", "防潮珠", "1g",           "", "件", "1件",        25, "25件"),
    (2, "040102", "防潮珠", "2g",           "", "件", "1件",         1, "1件"),
    (3, "040103", "防潮珠", "3gA",          "", "件", "1件",      None, None),
    (4, "040104", "防潮珠", "5g",           "", "件", "1件=5000包", None, None),
    (5, "040105", "防潮珠", "活性炭5g",     "", "件", "1件=4000包", None, None),
    (6, "040106", "防潮珠", "1g全透明20kg", "", "件", "1件=10000包", None, None),
    (7, "040107", "防潮珠", "2g全透明20kg", "", "件", "1件=10000包", None, None),
]


def parse_aux_qty(aux):
    """辅助数量 -> 件数，形如 '25件' / '1件'。"""
    if not aux:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)件$", aux)
    return float(m.group(1)) if m else ("FAIL", aux)


print("=" * 92)
print("行 编号     品名   规格              型号  基本单位 辅助单位       库存 辅助数量")
print("=" * 92)
for r in ROWS:
    print("%-2d %-7s %-6s %-17s %-4s %-4s %-13s %-4s %s" % (
        r[0], r[1], r[2], r[3], r[4] or "(空)", r[5], r[6],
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
    if stock is None and auxq is None:
        continue
    if stock is None or auxq is None or float(stock) != auxq:
        qerr.append((r[0], stock, auxq))
print("QTY CONSISTENCY ERRORS:", qerr)
print("AUX UNIT ERRORS:", [r[0] for r in ROWS
      if not re.match(r"^1件(?:=5000包|=4000包|=10000包)?$", r[6])])
