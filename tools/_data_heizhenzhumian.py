# -*- coding: utf-8 -*-
"""黑色珍珠棉 17 行商品清单（截图识读）+ 算术自检。"""
import re

# (行, 编号, 品名, 规格, 型号, 基本单位, 辅助单位, 库存, 辅助数量)
ROWS = [
    (1,  "05010201", "珍珠棉",       "2T平纹*100y(黑色)", "2平*100y(黑色)",   "码", "1支=100码", 92,    "92码"),
    (2,  "05010202", "珍珠棉 不要选", "3A*150y(黑色)",     "3A*150y(黑色)",    "码", "1支=150码", 72,    "72码"),
    (3,  "05010217", "珍珠棉",       "3A*210y(黑色)",     "2T*210y(黑色)",    "码", "1支=210码", 160,   "160码"),
    (4,  "05010203", "珍珠棉",       "3T平纹*100y(黑色)", "2.5T*100y(黑色)",  "码", "1支=100码", 506.5, "5支6.5码"),
    (5,  "05010204", "珍珠棉",       "4T*50y(黑色)",      "4T*50y(黑色)",     "码", "1支=50码",  None, None),
    (6,  "05010205", "珍珠棉",       "4T平纹*50y(黑色)",  "4T平纹*50y(黑色)", "码", "1支=50码",  None, None),
    (7,  "05010206", "珍珠棉 不要选", "4T*100y(黑色)",     "4T*100y(黑色)",    "码", "1支=100码", 19,    "19码"),
    (8,  "05010216", "珍珠棉",       "4T*105y(黑色)",     "3.5T*105y(黑色)",  "码", "1支=105码", 160,   "1支55码"),
    (9,  "05010207", "珍珠棉",       "5T*50y(黑色)",      "5T*50y(黑色)",     "码", "1支=50码",  479.5, "9支29.5码"),
    (10, "05010208", "珍珠棉",       "6T*50y(黑色)",      "6T*50y(黑色)",     "码", "1支=50码",  364.5, "7支14.5码"),
    (11, "05010209", "珍珠棉",       "7T*50y(黑色)",      "7T*50y(黑色)",     "码", "1支=50码",  None, None),
    (12, "05010210", "珍珠棉",       "8T*50y(黑色)",      "8T*50y(黑色)",     "码", "1支=50码",  103.3, "2支3.3码"),
    (13, "05010211", "珍珠棉",       "10T*50y(黑色)",     "10T*50y(黑色)",    "码", "1支=50码",  222.5, "4支22.5码"),
    (14, "05010212", "珍珠棉",       "12T*25y(黑色)",     "12T*25y(黑色)",    "码", "1支=25码",  23,    "23码"),
    (15, "05010213", "珍珠棉",       "15T*25y(黑色)",     "15T*25y(黑色)",    "码", "1支=25码",  20,    "20码"),
    (16, "05010214", "珍珠棉",       "18T*25y(黑色)",     "18T*25y(黑色)",    "码", "1支=25码",  None, None),
    (17, "05010215", "珍珠棉",       "20T*25y(黑色)",     "20T*25y(黑色)",    "码", "1支=25码",  34.5,  "1支9.5码"),
]


def parse_aux(aux):
    """'5支6.5码' -> (5, 6.5); '92码' -> (0, 92)"""
    if not aux:
        return None
    m = re.match(r"^(?:(\d+)支)?(\d+(?:\.\d+)?)码$", aux)
    if not m:
        return ("PARSE_FAIL", aux)
    return (int(m.group(1) or 0), float(m.group(2)))


def parse_ypp(aux_unit):
    m = re.match(r"^1支=(\d+)码$", aux_unit)
    return int(m.group(1)) if m else None


print("=" * 92)
print("行  编号       辅助单位     YPP   库存     辅助数量      支数  散码   支*YPP+散   自检")
print("=" * 92)
all_ok = True
for r in ROWS:
    line, code, name, spec, model, bu, au, stock, auxq = r
    ypp = parse_ypp(au)
    pq = parse_aux(auxq)
    if stock is None:
        calc = "—"
        ok = pq is None
    else:
        pieces, loose = pq
        calc = pieces * ypp + loose
        ok = abs(calc - stock) < 1e-6
    if not ok:
        all_ok = False
    print("%-3d %-9s %-10s %-6s %-8s %-12s %-5s %-6s %-10s %s"
          % (line, code, au, ypp, stock if stock is not None else "NULL",
             auxq or "NULL", pq[0] if pq else "—", pq[1] if pq else "—",
             calc, "OK" if ok else "FAIL"))
print("=" * 92)
print("ALL ARITHMETIC OK:", all_ok)
print("ROWS:", len(ROWS))
print("UNIQUE CODES:", len(set(r[1] for r in ROWS)))
print("CODES SORTED:", sorted(r[1] for r in ROWS))
print("FW BRACKET CHECK:", all("（" not in x and "）" not in x for r in ROWS for x in (r[3], r[4])))
