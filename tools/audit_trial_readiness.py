# -*- coding: utf-8 -*-
"""试运行前的工程体检 —— 收集「待改进空间」的客观证据。

查 6 项:
  ① 复杂度热点:业务文件里最大的若干个(行数 + 所含函数数)
  ② tools/ 构成:长期守门工具 vs 一次性建档/裁图脚本(堆积风险)
  ③ 全站原生弹框残留:alert/confirm/prompt(嵌入式浏览器里会冻页)
  ④ 模板内联 JS 体量:单页脚本块大小(前端复杂度集中点)
  ⑤ 文档体量:CLAUDE.md / 开发说明README.MD / docs/ 的膨胀趋势
  ⑥ 数据库规模:表数与关键表行数

用法:
    python tools/audit_trial_readiness.py
"""
import os
import re
import sqlite3
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'worklog.db')

BIZ_DIRS = ['blueprints', 'models', 'templates', 'static']
EXTS = {'.py', '.html', '.js', '.css'}


def rel(p):
    return os.path.relpath(p, ROOT).replace('\\', '/')


def count(path):
    with open(path, 'r', encoding='utf-8', errors='ignore') as f:
        return sum(1 for _ in f)


def sec(t):
    print()
    print("=" * 76)
    print(t)
    print("=" * 76)


def hotspots():
    sec("① 复杂度热点（业务文件 · 行数 Top 18）")
    rows = []
    for d in BIZ_DIRS:
        base = os.path.join(ROOT, d)
        for dp, dns, fns in os.walk(base):
            dns[:] = [x for x in dns if x not in ('__pycache__', 'vendor')]
            for fn in fns:
                if os.path.splitext(fn)[1].lower() not in EXTS:
                    continue
                p = os.path.join(dp, fn)
                try:
                    n = count(p)
                except OSError:
                    continue
                src = open(p, 'r', encoding='utf-8', errors='ignore').read()
                funcs = len(re.findall(r'\bfunction\s+\w+|\bdef\s+\w+', src))
                rows.append((n, funcs, rel(p)))
    rows.sort(reverse=True)
    print("%8s %8s  %s" % ("行数", "函数数", "文件"))
    print("-" * 76)
    for n, f, p in rows[:18]:
        flag = '  ⚠' if n > 1500 else ''
        print("%8d %8d  %s%s" % (n, f, p, flag))
    big = [r for r in rows if r[0] > 1000]
    print("-" * 76)
    print("  >1000 行的业务文件: %d 个,合计 %s 行" % (len(big), "{:,}".format(sum(r[0] for r in big))))


def tools_breakdown():
    sec("② tools/ 构成（长期工具 vs 一次性脚本 · 堆积风险）")
    base = os.path.join(ROOT, 'tools')
    longterm, onetime, other = [], [], []
    for dp, dns, fns in os.walk(base):
        dns[:] = [x for x in dns if x not in ('__pycache__', 'vendor')
                  and not x.startswith('_crops_')]
        for fn in fns:
            if not fn.endswith('.py'):
                continue
            p = os.path.join(dp, fn)
            n = count(p)
            r = rel(p)
            if fn.startswith('_'):
                onetime.append((n, r))
            elif fn.startswith(('check_', 'verify_', 'stock_', 'audit_')):
                longterm.append((n, r))
            else:
                other.append((n, r))
    for label, lst in (('长期守门工具 check_/verify_/stock_/audit_', longterm),
                       ('一次性脚本 _ 前缀', onetime),
                       ('其他', other)):
        print("  %-42s %4d 个  %8s 行" % (label, len(lst), "{:,}".format(sum(x[0] for x in lst))))
    print()
    onetime.sort(reverse=True)
    print("  一次性脚本 Top 10（都在 tools/ 里躺着）:")
    for n, r in onetime[:10]:
        print("    %7d  %s" % (n, r))
    print("  ⚠️ _ 前缀脚本被 .gitignore 忽略 → 不会进仓,但会一直躺在磁盘上")
    print("     （它们是建档/裁图/校验的审计凭证,重跑即可再生成）")


def native_dialogs():
    sec("③ 全站原生弹框残留（alert / confirm / prompt）")
    base = os.path.join(ROOT, 'templates')
    total_a = total_c = total_p = 0
    rows = []
    for dp, dns, fns in os.walk(base):
        for fn in fns:
            if not fn.endswith('.html'):
                continue
            p = os.path.join(dp, fn)
            src = open(p, 'r', encoding='utf-8', errors='ignore').read()
            lines = src.splitlines()
            a = c = pr = 0
            for ln in lines:
                s = ln.strip()
                if s.startswith('//') or s.startswith('*') or s.startswith('<!--'):
                    continue
                a += len(re.findall(r'\balert\s*\(', ln))
                c += len(re.findall(r'(?<!Dialog)\bconfirm\s*\(', ln))
                pr += len(re.findall(r'\bprompt\s*\(', ln))
            if a or c or pr:
                rows.append((a + c + pr, rel(p), a, c, pr))
                total_a += a
                total_c += c
                total_p += pr
    rows.sort(reverse=True)
    print("%6s %6s %6s  %s" % ("alert", "conf", "prompt", "文件"))
    print("-" * 76)
    for tot, r, a, c, pr in rows:
        if tot:
            print("%6d %6d %6d  %s" % (a, c, pr, r))
    print("-" * 76)
    print("  合计: alert=%d  confirm=%d  prompt=%d" % (total_a, total_c, total_p))
    print("  ⚠️ 这些在嵌入式/无头浏览器里会**冻结整页**(服务端 API 一直 200,")
    print("     极易误判成后端挂了)。已清零的:出货/装柜/三页共用模板 + 全站 prompt。")


def inline_js_size():
    sec("④ 前端单页内联 JS 体量（每页 <script> 块的行数 Top 12）")
    base = os.path.join(ROOT, 'templates')
    rows = []
    for dp, dns, fns in os.walk(base):
        for fn in fns:
            if not fn.endswith('.html'):
                continue
            p = os.path.join(dp, fn)
            src = open(p, 'r', encoding='utf-8', errors='ignore').read()
            for m in re.finditer(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', src, re.S):
                body = m.group(1)
                n = body.count('\n')
                if n > 40:
                    rows.append((n, rel(p)))
    rows.sort(reverse=True)
    for n, r in rows[:12]:
        print("  %6d 行  %s" % (n, r))
    print("  合计内联 JS 块: %d 个(>40 行的 %d 个)" % (len(rows), len(rows)))


def docs_size():
    sec("⑤ 文档体量")
    for p in ('CLAUDE.md', '开发说明README.MD'):
        fp = os.path.join(ROOT, p)
        if os.path.exists(fp):
            print("  %-42s %6d 行" % (p, count(fp)))
    d = os.path.join(ROOT, 'docs')
    if os.path.isdir(d):
        tot = 0
        n = 0
        for dp, dns, fns in os.walk(d):
            for fn in fns:
                if fn.endswith('.md'):
                    tot += count(os.path.join(dp, fn))
                    n += 1
        print("  %-42s %6d 行 (%d 个文件)" % ('docs/**/*.md', tot, n))
    print("  ⚠️ CLAUDE.md 是 AI 协作上下文,过长会挤占上下文预算 →")
    print("     细节应下沉到 docs/,CLAUDE.md 只留「口径 + 索引 + 守门规则」。")


def db_size():
    sec("⑥ 数据库规模")
    if not os.path.exists(DB):
        print("  (找不到 worklog.db)")
        return
    conn = sqlite3.connect(DB)
    cur = conn.cursor()
    tabs = [r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    print("  表数 = %d" % len(tabs))
    keys = ['product', 'shipping_orders', 'shipping_records', 'shipping_images',
            'inbound_orders', 'inbound_records', 'inbound_images',
            'loading_orders', 'loading_order_records', 'loading_order_images',
            'stock_ledger', 'product_stock', 'stock_postings',
            'stock_count_items', 'ocr_match_event', 'audit_log', 'staff']
    for t in keys:
        try:
            n = cur.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
            print("    %-26s %8d 行" % (t, n))
        except sqlite3.Error:
            pass
    try:
        sz = os.path.getsize(DB)
        print("  worklog.db 文件 = %.1f MB" % (sz / 1024.0 / 1024.0))
    except OSError:
        pass
    conn.close()


def main():
    print("丰源工作台 · 试运行前工程体检")
    print("工作目录: %s" % ROOT)
    hotspots()
    tools_breakdown()
    native_dialogs()
    inline_js_size()
    docs_size()
    db_size()
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
