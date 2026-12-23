# -*- coding: utf-8 -*-
"""把 docs/guide/database.md 里的表行数 / source 分布 / 汇总句刷成当前库实测值（只写 docs/guide/database.md）。

背景：`scratchtools/_sync_database_md_snapshots.py` 是一次性的（12-05 那批写死的
旧值 + `assert n == 1`），再跑一次会因为文档里数字已变而直接失败。
本脚本改成**按结构定位、按实测取数**，可反复跑（幂等）：

  - `**行数**：N` 行 → 由所属 `### \\`表名\\`` 决定写哪个表的实测值
  - 带「行数」列的表（§2 摆放图 / §8 基础记录）→ 按列位置替换
  - §1 汇总句、`source` 分布表、SKU 覆盖句、分类层级句 → 定点重建
  - 文首/文中的 `2026-12-05` 快照日期 → 刷新日期

用法：
    python scratchtools/_refresh_database_md_rows.py            # 演练，打印每处 old → new
    python scratchtools/_refresh_database_md_rows.py --apply    # 落盘

只读连接 `mode=ro`，不碰生产库；只写 docs/guide/database.md（CLAUDE.md 已于 2026-12-11 不再存行数）。
"""
import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path('D:/WORKLOG-APP')
DOC = ROOT / 'docs/guide/database.md'
DB = ROOT / 'worklog.db'
STAMP = '2026-12-23'

con = sqlite3.connect(f'file:{DB}?mode=ro', uri=True)


def n(t, where=''):
    sql = f'SELECT COUNT(*) FROM "{t}"' + (f' WHERE {where}' if where else '')
    return con.execute(sql).fetchone()[0]


def src(t):
    rows = dict(con.execute(
        f'SELECT source, COUNT(*) FROM "{t}" GROUP BY source').fetchall())
    return rows


CHANGES = []
text = DOC.read_text(encoding='utf-8')
lines = text.split('\n')


def sub_line(idx, old, new):
    """整行替换（idx 为 0 基），幂等：相同则跳过。"""
    if lines[idx] != old:
        raise SystemExit(f'L{idx+1} 内容与预期不符，拒绝改动：\n  期望: {old[:90]}\n  实得: {lines[idx][:90]}')
    if old != new:
        CHANGES.append((idx + 1, old, new))
        lines[idx] = new


# ── 1. `**行数**：N` 按所属表替换 ─────────────────────────────────────
cur = None
for i, ln in enumerate(lines):
    m = re.match(r'^###\s+`([a-zA-Z_][a-zA-Z0-9_]*)`', ln)
    if m:
        cur = m.group(1)
        continue
    m = re.match(r'^(\*\*行数\*\*：)([\d,]+)', ln)
    if m and cur:
        try:
            actual = n(cur)
        except sqlite3.OperationalError:
            continue
        new = f'{m.group(1)}{actual:,}' + ln[m.end():]
        if new != ln:
            CHANGES.append((i + 1, ln, new))
            lines[i] = new

# ── 2. 带「行数」列的表 ───────────────────────────────────────────────
i = 0
while i < len(lines):
    ln = lines[i]
    if ln.startswith('|') and '行数' in ln and '---' not in ln:
        cols = [c.strip() for c in ln.strip('|').split('|')]
        if '行数' in cols:
            ci = cols.index('行数')
            j = i + 2  # 跳过分隔行
            while j < len(lines) and lines[j].startswith('|'):
                cells = [c.strip() for c in lines[j].strip('|').split('|')]
                if len(cells) > ci:
                    m = re.fullmatch(r'`([a-z_][a-z0-9_]*)`', cells[0])
                    if m and re.fullmatch(r'[\d,]+', cells[ci]):
                        try:
                            actual = n(m.group(1))
                        except sqlite3.OperationalError:
                            actual = None
                        if actual is not None:
                            cells[ci] = f'{actual:,}'
                            new = '| ' + ' | '.join(cells) + ' |'
                            if new != lines[j]:
                                CHANGES.append((j + 1, lines[j], new))
                                lines[j] = new
                j += 1
            i = j - 1
    i += 1

# ── 3. 定点句子 ───────────────────────────────────────────────────────
def repl(old, new):
    """定点替换一行；已替换过（old 不在、new 在）则静默跳过 → 可反复跑。"""
    for k, ln in enumerate(lines):
        if old in ln:
            if old == new:
                return
            CHANGES.append((k + 1, old, new))
            lines[k] = ln.replace(old, new, 1)
            return
    for ln in lines:
        if new in ln:
            return
    raise AssertionError(f'既无旧串也无新串，找不到: {old[:70]}')


def repl_re(pattern, make_new, label, whole_line=False):
    """正则版定点替换（2026-12-23 加）。

    为什么需要：原来的 `repl()` 靠**字面量**锚点（写死旧值 + 命中即断言），
    文档里的数字一漂就断言失败 —— 正是本项目反复踩的「清单漂移」坑。
    这里改成**按结构匹配**，日期/数字由实测重算，脚本可反复跑。

    ⚠️ whole_line=False（默认）时**只替换匹配到的片段**，行的其余内容原样保留；
       whole_line=True 时整行替换（用于「这行就是这个句子」的场景）。
    ⚠️ 踩坑记录：初版误写成 `lines[k] = new`（整行覆盖），
       把「> **实测口径**（…）：SQLite / WAL，…；」这种**前后都有内容**的行截断了。
       凡是行内多处内容，只用正则 sub，别整行覆盖。
    """
    rx = re.compile(pattern)
    for k, ln in enumerate(lines):
        m = rx.search(ln)
        if not m:
            continue
        if whole_line:
            new = make_new(m)
        else:
            new = rx.sub(lambda _m: make_new(_m), ln, count=1)
        if new != ln:
            CHANGES.append((k + 1, ln, new))
            lines[k] = new
        return
    raise AssertionError(f'正则锚点未命中: {label} / {pattern[:70]}')


def fmt(x):
    return f'{x:,}'


# §1 汇总句
so, sr, si = n('shipping_orders'), n('shipping_records'), n('shipping_images')
io_, ir, ii = n('inbound_orders'), n('inbound_records'), n('inbound_images')
lo, lr, li = n('loading_orders'), n('loading_order_records'), n('loading_order_images')
old44 = [l for l in lines if re.match(r'^\d{4}-\d{2}-\d{2} 实测：出货', l)]
assert len(old44) == 1, '找不到 §1 汇总句'
repl_re(r'^\d{4}-\d{2}-\d{2} 实测：出货.*$',
        lambda m: (f'{STAMP} 实测：出货 {fmt(so)} 订单 / {fmt(sr)} 记录 / {fmt(si)} 图片；'
                   f'入库 {fmt(io_)} / {fmt(ir)} / {fmt(ii)}；装柜 {fmt(lo)} / {fmt(lr)} / {fmt(li)}。'),
        '§1 汇总句', whole_line=True)

# source 分布表三行（在「source 实测分布」标题之后的表内定位，避免撞上 §1 的同构表格）
src_head = next(i for i, l in enumerate(lines) if l.startswith('**`source` 实测分布'))
for biz, tbl in (('出货', 'shipping_images'), ('入库', 'inbound_images'), ('装柜', 'loading_order_images')):
    s = src(tbl)
    old = next((l for l in lines[src_head:src_head + 12]
                if l.startswith(f'| {biz} |') and l.count('|') == 6), None)
    assert old, f'找不到 {biz} source 行'
    cells = [c.strip() for c in old.strip('|').split('|')]
    vals = [fmt(s.get('upload', 0)), fmt(s.get('placement', 0)), fmt(s.get('ai', 0))]
    tail = cells[4] if cells[4] == '未接入' else fmt(s.get('copy_paper_label', 0))
    repl(old, '| ' + ' | '.join([biz] + vals + [tail]) + ' |')

# SKU 覆盖句（按结构匹配，数字由实测重算 —— 不再写死旧值）
repl_re(r'\d[\d,]* 个 SKU 中仅 \d[\d,]* 个有 `product_stock` 行',
        lambda m: f'{fmt(n("product"))} 个 SKU 中仅 {fmt(n("product_stock"))} 个有 `product_stock` 行',
        'SKU 覆盖句')

# 快照日期（统一刷成 STAMP；正则容忍任意旧日期）
repl_re(r'\*\*实测口径\*\*（\d{4}-\d{2}-\d{2}[^）]*，只读连接）',
        lambda m: f'**实测口径**（{STAMP}，只读连接）', '实测口径')
repl_re(r'本文件的行数统一标 \d{4}-\d{2}-\d{2} 实测值',
        lambda m: f'本文件的行数统一标 {STAMP} 实测值', '行数统一标')
repl_re(r'\*\*`source` 实测分布（\d{4}-\d{2}-\d{2}）\*\*',
        lambda m: f'**`source` 实测分布（{STAMP}）**', 'source 分布日期')
repl_re(r'\*\*实测层级（\d{4}-\d{2}-\d{2}）\*\*',
        lambda m: f'**实测层级（{STAMP}）**', '实测层级日期')
repl_re(r'（\d{4}-\d{2}-\d{2} 抽离，\d{4}-\d{2}-\d{2} 复核行数）',
        lambda m: f'（2026-12-05 抽离，{STAMP} 复核行数）', '抽离说明')

# 索引 / 视图口径（表数、显式索引数、autoindex 数都在库里现算）
explicit = con.execute(
    "SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND sql IS NOT NULL").fetchone()[0]
auto = con.execute(
    "SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND sql IS NULL").fetchone()[0]
views = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0]
repl_re(r'\*\*\d+ 个索引\*\*（\d+ 显式 \+ \d+ 个 UNIQUE 隐式 autoindex）、\*\*\d+ 个视图\*\*',
        lambda m: f'**{explicit + auto} 个索引**（{explicit} 显式 + {auto} 个 UNIQUE 隐式 autoindex）、**{views} 个视图**',
        '索引 / 视图口径')

# ── 输出 ─────────────────────────────────────────────────────────────
print(f'共 {len(CHANGES)} 处待改')
for ln, old, new in CHANGES:
    print(f'  L{ln}: {old[:78]}')
    print(f'       → {new[:78]}')

if '--apply' not in sys.argv:
    print('\n（演练模式，加 --apply 落盘）')
    raise SystemExit(0)

DOC.write_text('\n'.join(lines), encoding='utf-8', newline='')
print('\n已写入 docs/guide/database.md')
con.close()
