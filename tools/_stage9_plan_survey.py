# -*- coding: utf-8 -*-
"""阶段 9（出货扣减）规划调研 —— **只读**，不写库。

为什么留这个脚本:
    `docs/superpowers/plans/2026-11-21-库存管理-阶段9-出货扣减.md` 里所有
    标「实测」的数字都出自这里,留档是为了**可复现** —— 库是活的,
    数字会漂,任何时候重跑一遍就知道口径有没有变。

⚠️ **只读**:本脚本只 SELECT,不改任何数据、不建表、不写文件。

用法:
    python tools\\_stage9_plan_survey.py

产出分三段:
    §1 数据规模与形态     —— 出货/装柜明细的量、单位、匹配率
    §2 装柜 vs 出货 重叠  —— 证明「同一批货被记两次」的 58% 重叠率
    §3 可折算性            —— 单位对不对得上 base_unit、引擎能不能折
"""
import sqlite3

DB = r'D:\worklog-app\worklog.db'
c = sqlite3.connect(DB)


def head(t):
    print('\n' + '=' * 62)
    print(t)
    print('=' * 62)


# ── §1 数据规模与形态 ────────────────────────────────────────────────
head('§1 数据规模与形态')

print('--- 库存系统 7 张表（阶段 9 起点：全空）---')
for t in ['stock_postings', 'stock_ledger', 'product_stock', 'stock_counts',
          'stock_count_items', 'stock_posting_skips', 'warehouses']:
    print(f'   {t:24s}', c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0])

print('\n--- 三套订单规模 ---')
for t in ['shipping_orders', 'shipping_records', 'loading_orders',
          'loading_order_records', 'inbound_orders', 'inbound_records']:
    print(f'   {t:24s}', c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0])

print('\n--- 锁定状态分布 ---')
print('   shipping ', c.execute(
    'SELECT is_locked, COUNT(*) FROM shipping_orders GROUP BY is_locked').fetchall())
print('   loading  ', c.execute(
    'SELECT is_locked, COUNT(*) FROM loading_orders GROUP BY is_locked').fetchall())

print('\n--- 出货明细 单位分布（决定折算难度）---')
for r in c.execute('SELECT unit, COUNT(*) FROM shipping_records '
                   'GROUP BY unit ORDER BY 2 DESC'):
    print('   ', r)

print('\n--- 出货明细 数量形态 ---')
neg = c.execute("SELECT COUNT(*) FROM shipping_records "
                "WHERE quantity LIKE '-%'").fetchone()[0]
zero = c.execute("SELECT COUNT(*) FROM shipping_records "
                 "WHERE TRIM(quantity)='0'").fetchone()[0]
frac = c.execute("SELECT COUNT(*) FROM shipping_records "
                 "WHERE quantity LIKE '%.%'").fetchone()[0]
tot = c.execute('SELECT COUNT(*) FROM shipping_records').fetchone()[0]
print(f'   总行数={tot}  负数={neg}  零值={zero}  含小数={frac}')

print('\n--- 装柜明细 里的非数字数量行（会被判 bad_qty 跳过）---')
for r in c.execute("SELECT id, order_pk, product_name, specification, quantity, unit "
                   "FROM loading_order_records WHERE quantity LIKE '-%'"):
    print('   ', r)


# ── §2 装柜 vs 出货 重叠（问题 1 的实证）────────────────────────────
head('§2 装柜 vs 出货 重叠 —— 「同一批货被记两次」的实证')

q = c.execute("""SELECT COUNT(*) FROM loading_order_records lr
                  WHERE EXISTS (SELECT 1 FROM shipping_records sr
                                WHERE sr.product_name = lr.product_name
                                  AND sr.specification = lr.specification)""").fetchone()[0]
ltot = c.execute('SELECT COUNT(*) FROM loading_order_records').fetchone()[0]
print(f'   装柜明细 {ltot} 行，其中 {q} 行在出货明细里出现过同名同规格 '
      f'({100.0 * q / max(ltot, 1):.1f}%)')
print('   → 两张表记的是同一批货的两个环节（备货 → 装车）')
print('   → 若两处都做扣减，同一批货会被扣两次 → 库存腰斩')
print('\n   ⚠️ 两张表没有任何外键关联：')
print('      loading_orders 无指向 shipping_orders 的字段')
print('      order_num 也不是货单号（出货侧 order_num=1 出现 751 次）')

print('\n--- 抽样印证 ---')
for oid in [r[0] for r in c.execute('SELECT id FROM loading_orders ORDER BY id LIMIT 3')]:
    print(f'   装柜单 #{oid}')
    for r in c.execute('SELECT product_name, specification, quantity, unit '
                       'FROM loading_order_records WHERE order_pk=? LIMIT 5', (oid,)):
        print('      ', r)
for oid in [r[0] for r in c.execute(
        "SELECT id FROM shipping_orders WHERE date>='2026-05-07' AND date<='2026-05-20' "
        "ORDER BY id LIMIT 2")]:
    print(f'   出货单 #{oid}')
    for r in c.execute('SELECT product_name, specification, quantity, unit '
                       'FROM shipping_records WHERE order_pk=? LIMIT 5', (oid,)):
        print('      ', r)


# ── §3 可折算性 ─────────────────────────────────────────────────────
head('§3 可折算性 —— 引擎能不能把出货数量折算到 base_unit')

matched = c.execute("""SELECT COUNT(*) FROM shipping_records sr JOIN product p
                        ON p.product_name = sr.product_name
                       AND p.specification = sr.specification""").fetchone()[0]
print(f'   精确匹配 product（品名+规格）: {matched}/{tot} '
      f'({100.0 * matched / max(tot, 1):.1f}%)')

direct = c.execute("""SELECT COUNT(*) FROM shipping_records sr JOIN product p
                      ON p.product_name = sr.product_name
                     AND p.specification = sr.specification
                      WHERE sr.unit = p.base_unit
                         OR (sr.unit='y' AND p.base_unit='码')""").fetchone()[0]
print(f'   └ 其中单位直接等于 base_unit 的: {direct}/{matched} '
      f'({100.0 * direct / max(matched, 1):.1f}%)')
print('   └ 其余要靠引擎的 YPP / 件数换算规则（支→码 等）')

print('\n--- 出货明细 在 product_units 里有折算规则的比例（按品名）---')
q2 = c.execute("""SELECT COUNT(*) FROM shipping_records sr
                  WHERE EXISTS (SELECT 1 FROM product_units pu
                                WHERE pu.product_name = sr.product_name)""").fetchone()[0]
print(f'   {q2}/{tot} ({100.0 * q2 / max(tot, 1):.1f}%)')

print('\n--- product.base_unit 分布（引擎 UNIT_ALIAS 已覆盖 y→码）---')
for r in c.execute('SELECT base_unit, COUNT(*) FROM product GROUP BY base_unit '
                   'ORDER BY 2 DESC LIMIT 12'):
    print('   ', r)

print('\n--- 装柜明细 匹配率（更差，所以阶段 9 不做出装柜扣减）---')
lnamed = c.execute("""SELECT COUNT(*) FROM loading_order_records r JOIN product p
                       ON p.product_name=r.product_name
                      AND p.specification=r.specification""").fetchone()[0]
print(f'   精确匹配 {lnamed}/{ltot} ({100.0 * lnamed / max(ltot, 1):.1f}%)')

print('\n' + '=' * 62)
print('（只读脚本，未做任何写操作）')
print('=' * 62)
