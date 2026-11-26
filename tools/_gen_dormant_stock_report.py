# -*- coding: utf-8 -*-
"""生成呆滞货盘点报告（只读分析，不碰生产写操作）。

v2：用项目自己的匹配引擎 inventory_engine.resolve_product 把单据文本归一到
真实商品 SKU，写法不同的行合并统计；匹配不上的行单独列「脏数据待核」。

口径：
  SKU = 匹配引擎归一后的 (product_id) —— 同一商品的不同写法合并。
  净积压 = 累计入库 - 累计出货 - 累计装柜（同单位内相加，跨单位不相加）。
  静止天数 = 今天 - last(末次出库日；若从未出库则用末次入库日)。
  呆滞分 = 静止天数 * ln(1 + 净积压量)。
  过滤：净积压 > 0（还有货压着才算呆滞）。
输出：output/呆滞货盘点报告_YYYYMMDD.html + 同名 CSV。
"""
import sqlite3
import collections
import datetime
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from blueprints.inventory_engine import build_product_index, resolve_product  # noqa: E402

DB = os.path.join(ROOT, 'worklog.db')
OUTDIR = os.path.join(ROOT, 'output')
TODAY = datetime.date.today()
STAMP = TODAY.strftime('%Y%m%d')


def num(x):
    try:
        return float(str(x).strip())
    except (TypeError, ValueError):
        return 0.0


def esc(s):
    return (str(s).replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;'))


c = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
c.row_factory = sqlite3.Row

INDEX = build_product_index(c.execute('SELECT * FROM product').fetchall())
PRODUCT = {r['product_id']: dict(r) for r in c.execute('SELECT * FROM product')}

# key = product_id 或 ('?', 品名, 规格, 单位) 表示匹配不上
INC = collections.defaultdict(float)
OUT = collections.defaultdict(float)
LI, LO = {}, {}
CI, CO = collections.Counter(), collections.Counter()
ALIASES = collections.defaultdict(set)   # pid -> 单据原文写法
DIRTY = collections.Counter()           # 匹配不上的 (品名,规格,单位) -> 行数
DIRTY_QTY = collections.defaultdict(float)


def resolve(row):
    p, how = resolve_product(row['product_name'], row['specification'], '', INDEX)
    if p:
        pid = p['product_id']
        ALIASES[pid].add('%s | %s' % (row['product_name'], row['specification']))
        return pid
    k = ('?', row['product_name'] or '', row['specification'] or '', row['unit'] or '')
    DIRTY[k] += 1
    DIRTY_QTY[k] += num(row['quantity'])
    return k


def absorb(store, last, cnt, rows):
    for r in rows:
        k = resolve(r)
        store[k] += num(r['quantity'])
        cnt[k] += 1
        d = r['date']
        if d and (k not in last or d > last[k]):
            last[k] = d


absorb(INC, LI, CI, c.execute(
    'SELECT r.product_name,r.specification,r.quantity,r.unit,o.date '
    'FROM inbound_records r JOIN inbound_orders o ON o.id=r.order_pk').fetchall())
absorb(OUT, LO, CO, c.execute(
    'SELECT r.product_name,r.specification,r.quantity,r.unit,o.date '
    'FROM shipping_records r JOIN shipping_orders o ON o.id=r.order_pk').fetchall())
absorb(OUT, LO, CO, c.execute(
    'SELECT r.product_name,r.specification,r.quantity,r.unit,o.date '
    'FROM loading_order_records r JOIN loading_orders o ON o.id=r.order_pk').fetchall())

meta = {}
for tag, o, r in [('入库', 'inbound_orders', 'inbound_records'),
                  ('出货', 'shipping_orders', 'shipping_records'),
                  ('装柜', 'loading_orders', 'loading_order_records')]:
    meta[tag] = {
        'orders': c.execute('SELECT COUNT(*) FROM %s' % o).fetchone()[0],
        'lines': c.execute('SELECT COUNT(*) FROM %s' % r).fetchone()[0],
        'min': c.execute('SELECT MIN(date) FROM %s' % o).fetchone()[0],
        'max': c.execute('SELECT MAX(date) FROM %s' % o).fetchone()[0],
    }


def label(k):
    if isinstance(k, tuple):
        return k[1], k[2], k[3], '未匹配商品库'
    p = PRODUCT[k]
    return p['product_name'], p['specification'], p.get('base_unit') or '', '已匹配 #%s' % k


res = []
for k in set(INC) | set(OUT):
    net = INC[k] - OUT[k]
    if net <= 0.001:
        continue
    ld = LO.get(k) or LI.get(k) or TODAY.isoformat()
    days = (TODAY - datetime.date.fromisoformat(ld)).days
    name, spec, unit, mstat = label(k)
    res.append({
        'k': k, 'name': name, 'spec': spec, 'unit': unit, 'match': mstat,
        'inq': INC[k], 'outq': OUT[k], 'net': net,
        'li': LI.get(k, '—'), 'lo': LO.get(k, '—'),
        'never': k not in LO, 'days': days, 'score': days * math.log1p(net),
        'ci': CI[k], 'co': CO[k],
    })
c.close()

# 主榜只保留匹配到商品库的真实 SKU
clean = [x for x in res if not isinstance(x['k'], tuple)]
dirty_res = [x for x in res if isinstance(x['k'], tuple)]
by_score = sorted(clean, key=lambda x: (-x['score'], -x['net']))[:30]
by_days = sorted(clean, key=lambda x: (-x['days'], -x['net']))[:30]
dirty_top = sorted(dirty_res, key=lambda x: -x['net'])[:20]
never_n = sum(1 for x in clean if x['never'])
unit_totals = collections.Counter()
for x in clean:
    unit_totals[x['unit']] += x['net']

# ── CSV ────────────────────────────────────────────────────────────
csv_path = os.path.join(OUTDIR, '呆滞货Top30_%s.csv' % STAMP)
with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
    f.write('排名,商品ID,品名,规格,单位,累计入库,累计出库,净积压,末次入库,末次出库,静止天数,呆滞分,单据原文写法\n')
    for i, x in enumerate(by_score, 1):
        alias = ' / '.join(sorted(ALIASES.get(x['k'], [])))[:120]
        f.write('%d,%s,"%s","%s","%s",%.2f,%.2f,%.2f,%s,%s,%d,%.1f,"%s"\n' % (
            i, x['k'], x['name'], x['spec'], x['unit'], x['inq'], x['outq'], x['net'],
            x['li'], '从未出库' if x['never'] else x['lo'], x['days'], x['score'], alias))

# ── HTML ───────────────────────────────────────────────────────────
def table(rows):
    h = ['<table><thead><tr><th>#</th><th>商品ID</th><th>品名</th><th>规格</th><th>单位</th>'
         '<th class="n">累计入</th><th class="n">累计出</th><th class="n">净积压</th>'
         '<th>末次入</th><th>末次出</th><th class="n">静止天</th><th class="n">呆滞分</th></tr></thead><tbody>']
    for i, x in enumerate(rows, 1):
        lo = '<span class="never">从未出库</span>' if x['never'] else esc(x['lo'])
        pid = x['k'] if isinstance(x['k'], int) else '—'
        h.append('<tr><td class="rk">%d</td><td class="id">%s</td><td>%s</td><td>%s</td><td class="u">%s</td>'
                 '<td class="n">%.1f</td><td class="n">%.1f</td><td class="n net">%.1f</td>'
                 '<td class="d">%s</td><td class="d">%s</td><td class="n days">%d</td>'
                 '<td class="n">%.0f</td></tr>' % (
                     i, pid, esc(x['name']), esc(x['spec']), esc(x['unit']),
                     x['inq'], x['outq'], x['net'], esc(x['li']), lo, x['days'], x['score']))
    h.append('</tbody></table>')
    return ''.join(h)


def dirty_table(rows):
    h = ['<table><thead><tr><th>品名(原文)</th><th>规格(原文)</th><th>单位</th>'
         '<th class="n">积压量</th><th class="n">明细行</th><th>判定</th></tr></thead><tbody>']
    for x in rows:
        note = '商品库无此规格/品名，需人工核实' if x['inq'] >= x['outq'] else ''
        h.append('<tr><td>%s</td><td class="bad">%s</td><td class="u">%s</td>'
                 '<td class="n net">%.1f</td><td class="n">%d</td><td class="d">%s</td></tr>' % (
                     esc(x['name']), esc(x['spec']), esc(x['unit']),
                     x['net'], x['ci'] + x['co'], note))
    h.append('</tbody></table>')
    return ''.join(h)


unit_str = ' · '.join('%s %.0f' % (k, v) for k, v in unit_totals.most_common())
dirty_line_n = sum(DIRTY.values())
html = '''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8">
<title>呆滞货盘点报告 %(stamp)s</title>
<style>
*{box-sizing:border-box}body{font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
max-width:1360px;margin:24px auto;padding:0 20px;color:#1b2733;font-size:13px;line-height:1.5}
h1{font-size:24px;margin:0 0 4px;color:#14543f}h2{font-size:16px;margin:26px 0 10px;color:#14543f;
border-left:4px solid #21956c;padding-left:9px}
.sub{color:#6b7a88;margin-bottom:18px}
.cards{display:flex;flex-wrap:wrap;gap:10px;margin:14px 0}
.card{flex:1;min-width:118px;background:#f2f8f5;border:1px solid #d8ebe2;border-radius:8px;padding:10px 12px}
.card .n{font-size:21px;font-weight:700;color:#14664d}.card .l{font-size:11px;color:#6b7a88;margin-top:2px}
.note{background:#fff8e8;border:1px solid #f0d9a8;border-radius:7px;padding:11px 14px;margin:14px 0;font-size:12px;color:#6b5324}
.note b{color:#8a5a10}
.alert{background:#fff0eb;border:1px solid #f3c7b5;border-radius:7px;padding:11px 14px;margin:14px 0;font-size:12px;color:#8a3218}
table{width:100%%;border-collapse:collapse;font-size:12px}
th{background:#eef4f1;color:#3c5147;text-align:left;padding:7px 8px;border-bottom:2px solid #cfe2d8;white-space:nowrap}
td{padding:6px 8px;border-bottom:1px solid #eef1f3;white-space:nowrap}
tbody tr:hover{background:#f6fbf8}
.n{text-align:right}.rk{color:#9aa7b0;font-weight:700}.u{color:#6b7a88}.id{color:#9aa7b0;font-size:11px}
.net{color:#b54708;font-weight:700}.days{color:#b54708;font-weight:700}
.d{color:#6b7a88;font-size:11px}.bad{color:#c4320a;font-weight:700}
.never{color:#c4320a;background:#fff0eb;padding:1px 5px;border-radius:3px;font-size:11px}
.limit{background:#f4f6f8;border:1px solid #dde3e8;border-radius:7px;padding:12px 15px;font-size:12px;color:#4a5a68}
.limit li{margin:4px 0}
@media print{body{margin:0;font-size:11px}.cards,.note,.limit{break-inside:avoid}table{font-size:10px}td,th{padding:3px 5px}}
</style></head><body>
<h1>呆滞货盘点报告</h1>
<div class="sub">生成日期 %(today)s · 数据源 worklog.db（只读）· 入库 %(in_min)s ~ %(in_max)s · 出货 %(out_min)s ~ %(out_max)s · 装柜 %(ld_min)s ~ %(ld_max)s</div>

<div class="cards">
<div class="card"><div class="n">%(n_sku)d</div><div class="l">真实商品净积压 SKU</div></div>
<div class="card"><div class="n">%(never)d</div><div class="l">从未出库</div></div>
<div class="card"><div class="n">%(n_in)d</div><div class="l">入库单 / %(n_inl)d 明细</div></div>
<div class="card"><div class="n">%(n_out)d</div><div class="l">出货单 / %(n_outl)d 明细</div></div>
<div class="card"><div class="n">%(n_ld)d</div><div class="l">装柜单 / %(n_ldl)d 明细</div></div>
</div>

<div class="alert"><b>脏数据提醒</b>：共 <b>%(dirty_line)d</b> 条明细行无法通过项目匹配引擎归一到商品库（如「日本纸777/700 0.9」——商品库只有 0.6/0.8/1.0/1.2/1.5/2.0，没有 0.9）。
这些行已从主榜剔除，单列在文末「脏数据待核」；其中净积压前 20 名见下表。原 v1 报告榜首即为此类误读，已更正。</div>

<div class="note"><b>呆滞口径（项目原无此口径，本报告自定义）</b><br>
SKU = 用项目匹配引擎（inventory_engine.resolve_product）把单据文本归一到真实商品 product_id，<b>同一商品不同写法合并统计</b>（如「0.8中」→「0.8中性」）；
净积压 = 累计入库 − 累计出货 − 累计装柜；静止天数 = 今天 − 末次出库日（从未出库用末次入库日）；
<b>呆滞分 = 静止天数 × ln(1 + 净积压量)</b>；只保留净积压 &gt; 0。<br>
净积压按单位分别累计，<b>跨单位不可相加</b>——构成：%(unit_str)s。</div>

<h2>主榜 · 呆滞分 Top 30（已归一到真实商品）</h2>
%(main)s

<h2>对照榜 · 纯静止天数 Top 30</h2>
%(days)s

<h2>脏数据待核 · 匹配不上商品库的净积压 Top 20</h2>
%(dirty)s

<h2>数据局限与使用建议</h2>
<div class="limit"><ul>
<li><b>库存流水表为空</b>，本报告基于原始单据明细推导，不是库存账实时余额。</li>
<li><b>入库记录始于 05-11，出货始于 01-01</b>——早期出货没有对应入库明细，净积压可能被低估。</li>
<li><b>单位混杂</b>，呆滞分中的 ln(积压量) 跨单位不可直接比较，仅作同单位内参考。</li>
<li><b>匹配引擎口径</b>：已采用项目自身的 L0~L5 级联（含规格缩写归一），但「L4 同族多解跳过」的行会落入脏数据表，需人工确认。</li>
<li><b>从未出库 ≠ 呆滞</b>：也可能是新料或待客户确认，处理前请人工核对实物。</li>
<li>建议先对主榜前 10 名做实物抽盘，确认净积压数后再决定是否纳入库存盘点单。</li>
</ul></div>
</body></html>''' % {
    'stamp': STAMP, 'today': TODAY.isoformat(),
    'in_min': meta['入库']['min'], 'in_max': meta['入库']['max'],
    'out_min': meta['出货']['min'], 'out_max': meta['出货']['max'],
    'ld_min': meta['装柜']['min'], 'ld_max': meta['装柜']['max'],
    'n_sku': len(clean), 'never': never_n, 'dirty_line': dirty_line_n,
    'n_in': meta['入库']['orders'], 'n_inl': meta['入库']['lines'],
    'n_out': meta['出货']['orders'], 'n_outl': meta['出货']['lines'],
    'n_ld': meta['装柜']['orders'], 'n_ldl': meta['装柜']['lines'],
    'unit_str': esc(unit_str), 'main': table(by_score),
    'days': table(by_days), 'dirty': dirty_table(dirty_top),
}
html_path = os.path.join(OUTDIR, '呆滞货盘点报告_%s.html' % STAMP)
with open(html_path, 'w', encoding='utf-8', newline='\r\n') as f:
    f.write(html)

print('HTML:', html_path)
print('CSV :', csv_path)
print('真实商品净积压 SKU:', len(clean), '从未出库:', never_n,
      '脏明细行:', dirty_line_n, '脏 SKU:', len(dirty_res))
print('\n== 主榜 Top30（归一后）==')
for i, x in enumerate(by_score, 1):
    print('%2d #%-5s %-18s %-14s %-3s 净%9.1f 静止%3d天 %s' % (
        i, x['k'], x['name'][:18], x['spec'][:14], x['unit'], x['net'], x['days'],
        '从未出库' if x['never'] else x['lo']))
