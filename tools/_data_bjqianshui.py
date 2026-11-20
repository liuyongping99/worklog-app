# -*- coding: utf-8 -*-
"""B级潜水料节点 11 行商品清单（截图识读）+ 算术自检。"""
import re

# (行, 编号, 品名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
# 型号列全空；括号按规则写半角；图上有空格处保留
ROWS = [
    (1,  "02080201", "B级潜水胶", "1.0(黑色)",       "", "码", "1支=110码", 440,   "4支"),
    (2,  "02080202", "B级潜水胶", "1.5(黑色) 55y",   "", "码", "1支=55码",  56.5,  "1支1.5码"),
    (3,  "02080211", "B级潜水胶", "1.5(黑色) 110y",  "", "码", "1支=110码", None, None),
    (4,  "02080203", "B级潜水胶", "2.0(黑色)",       "", "码", "1支=55码",  443,   "8支3码"),
    (5,  "02080204", "B级潜水胶", "2.5(黑色)",       "", "码", "1支=55码",  None, None),
    (6,  "02080205", "B级潜水胶", "3.0(黑色)",       "", "码", "1支=55码",  None, None),
    (7,  "02080206", "B级潜水胶", "1.0(米黄色)",     "", "码", "1支=55码",  220.5, "4支0.5码"),
    (8,  "02080207", "B级潜水胶", "1.5(米黄色)",     "", "码", "1支=55码",  1,     "1码"),
    (9,  "02080208", "B级潜水胶", "2.0(米黄色)",     "", "码", "1支=55码",  935,   "17支"),
    (10, "02080209", "B级潜水胶", "2.5(米黄色)",     "", "码", "1支=55码",  None, None),
    (11, "02080210", "B级潜水胶", "3.0(米黄色)",     "", "码", "1支=55码",  None, None),
]


def parse_aux(aux):
    if not aux:
        return None
    m = re.match(r"^(?:(\d+)支)?(\d+(?:\.\d+)?)码$", aux)
    if m:
        return (int(m.group(1) or 0), float(m.group(2)))
    m2 = re.match(r"^(\d+)支$", aux)
    if m2:
        return (int(m2.group(1)), 0.0)
    return ("FAIL", aux)


def ypp(au):
    m = re.match(r"^1支=(\d+)码$", au)
    return int(m.group(1)) if m else None


print("=" * 84)
print("行 编号       辅助单位     YPP  库存    辅助数量     支 散码  支*YPP+散  自检")
print("=" * 84)
ok_all = True
for r in ROWS:
    line, code, name, spec, model, bu, au, stock, auxq = r
    y = ypp(au)
    pq = parse_aux(auxq)
    if stock is None:
        ok = pq is None
        calc = "—"
    else:
        pieces, loose = pq
        calc = pieces * y + loose
        ok = abs(calc - stock) < 1e-6
    if not ok:
        ok_all = False
    print("%-2d %-9s %-10s %-4s %-7s %-11s %-3s %-5s %-9s %s"
          % (line, code, au, y, stock if stock is not None else "NULL", auxq or "NULL",
             pq[0] if pq else "—", pq[1] if pq else "—", calc, "OK" if ok else "EXCEPTION"))
print("=" * 84)
print("ALL ARITHMETIC OK:", ok_all)
print("ROWS:", len(ROWS))
print("UNIQUE CODES:", len(set(r[1] for r in ROWS)))
print("CODES:", sorted(r[1] for r in ROWS))
print("FW BRACKET:", all("（" not in x and "）" not in x for r in ROWS for x in (r[3], r[4])))
