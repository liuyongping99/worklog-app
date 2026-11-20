# -*- coding: utf-8 -*-
"""环保潜水料节点 6 行商品清单（截图识读）+ 算术自检。

列映射（表头顺序）：序号|商品编号|商品全名|规格|型号|基本单位|基本码数|辅助单位|库存数量|辅助数量|预设售价1
本批：基本单位="码"、基本码数列空、辅助单位="1码"（1:1，无“支”概念）；
型号列全空；括号按规则写半角；品名“环保 潜水胶”中间一个空格按图保留。
"""
import re

# (行, 编号, 品名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
ROWS = [
    (1, "02080301", "环保 潜水胶", "1.0(黑色)", "", "码", "1码", None, None),
    (2, "02080302", "环保 潜水胶", "1.5(黑色)", "", "码", "1码", 35,  "35码"),
    (3, "02080303", "环保 潜水胶", "2.0(黑色)", "", "码", "1码", 114, "114码"),
    (4, "02080304", "环保 潜水胶", "2.5(黑色)", "", "码", "1码", None, None),
    (5, "02080305", "环保 潜水胶", "3.0(黑色)", "", "码", "1码", None, None),
    (6, "02080306", "环保 潜水胶", "1.5(白色)", "", "码", "1码", None, None),
]


def parse_aux(aux):
    """辅助数量 -> 码数。形如 '35码' / '114码'。"""
    if not aux:
        return None
    m = re.match(r"^(\d+(?:\.\d+)?)码$", aux)
    if m:
        return float(m.group(1))
    return ("FAIL", aux)


def ypp(au):
    """辅助单位 -> 每支码数。本批 '1码' -> 1（1:1）。"""
    m = re.match(r"^(\d+)码$", au)
    return int(m.group(1)) if m else None


print("=" * 78)
print("行 编号       规格        辅助单位  库存   辅助数量  码数  自检(码数*YPP)")
print("=" * 78)
ok_all = True
for r in ROWS:
    line, code, name, spec, model, bu, au, stock, auxq = r
    y = ypp(au)
    yards = parse_aux(auxq)
    if stock is None:
        ok = yards is None
        calc = "—"
    else:
        calc = yards * y
        ok = abs(calc - stock) < 1e-6
    if not ok:
        ok_all = False
    print("%-2d %-9s %-11s %-8s %-6s %-8s %-6s %s"
          % (line, code, spec, au, stock if stock is not None else "NULL",
             auxq or "NULL", calc, "OK" if ok else "EXCEPTION"))
print("=" * 78)
print("ALL ARITHMETIC OK:", ok_all)
print("ROWS:", len(ROWS))
print("UNIQUE CODES:", len(set(r[1] for r in ROWS)))
print("CODES:", sorted(r[1] for r in ROWS))
print("SPACE IN NAME:", all(r[2] == "环保 潜水胶" for r in ROWS))
print("FW BRACKET:", all("（" not in x and "）" not in x for r in ROWS for x in (r[2], r[3], r[4])))
