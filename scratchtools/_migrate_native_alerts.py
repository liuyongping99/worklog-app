# -*- coding: utf-8 -*-
"""把模板里的原生 alert(...) 迁移成页内 pageToast(...)。

为什么:原生 alert() 在嵌入式/无头浏览器里会**阻塞渲染线程** → 整页无响应
(服务端 API 却一直 200,极易误判成后端挂了)。统一改成页内 toast。

做法:逐字符扫描 + **括号配对**定位完整调用实参,不做正则近似匹配
      (实参里常有括号 / 字符串 / 三元表达式,正则会切错)。

跳过:注释行(行首 // * /*)、字符串字面量里的 "alert("、以及本来就不是调用的标识符。

用法:
    python tools/_migrate_native_alerts.py --dry     # 只看会改哪些
    python tools/_migrate_native_alerts.py --apply
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TARGETS = [
    'templates/shipping-records.html',
    'templates/loading-orders.html',
    'templates/inbound-records.html',
    'templates/_record_image_script.html',
    'templates/_smart_add_modal.html',
    'templates/_image_upload_modal.html',
]

# 这些行里的 alert 是「说明文字」,不是调用 → 跳过
SKIP_MARKERS = (
    '绝不用原生', '绝不退回', '不用原生', '原生 alert() 会',
)

# ── 语义分类：(文件, 行号) → kind ──────────────────────────────
# toast 自带图标 → 成功类走绿底, 校验类走黄底, 其余红底
KIND_SUCCESS = 'success'
KIND_WARN = 'warn'
KIND_ERROR = 'error'

KIND_OVERRIDE = {
    # 成功提示
    ('templates/shipping-records.html', 2049): KIND_SUCCESS,
    ('templates/_record_image_script.html', 975): KIND_SUCCESS,
    ('templates/_record_image_script.html', 1043): KIND_SUCCESS,
    ('templates/_record_image_script.html', 1085): KIND_SUCCESS,
    ('templates/_record_image_script.html', 1113): KIND_SUCCESS,
    ('templates/_smart_add_modal.html', 336): KIND_SUCCESS,
    # 校验 / 提醒类(不该用红色报错)
    ('templates/shipping-records.html', 889): KIND_WARN,
    ('templates/shipping-records.html', 1868): KIND_WARN,
    ('templates/shipping-records.html', 1869): KIND_WARN,
    ('templates/shipping-records.html', 2062): KIND_WARN,
    ('templates/shipping-records.html', 2386): KIND_WARN,
    ('templates/shipping-records.html', 2602): KIND_WARN,
    ('templates/shipping-records.html', 2607): KIND_WARN,
    ('templates/loading-orders.html', 1568): KIND_WARN,
    ('templates/loading-orders.html', 1579): KIND_WARN,
    ('templates/_smart_add_modal.html', 331): KIND_WARN,
    ('templates/_smart_add_modal.html', 399): KIND_WARN,
    ('templates/_smart_add_modal.html', 400): KIND_WARN,
    ('templates/_smart_add_modal.html', 601): KIND_WARN,
    ('templates/_smart_add_modal.html', 631): KIND_WARN,
    ('templates/_smart_add_modal.html', 1279): KIND_WARN,
    ('templates/_smart_add_modal.html', 1321): KIND_WARN,
    ('templates/_smart_add_modal.html', 1334): KIND_WARN,
    ('templates/_smart_add_modal.html', 1348): KIND_WARN,
    ('templates/_smart_add_modal.html', 1356): KIND_WARN,
    ('templates/_smart_add_modal.html', 1358): KIND_WARN,
    ('templates/_smart_add_modal.html', 1419): KIND_WARN,
    ('templates/_smart_add_modal.html', 1420): KIND_WARN,
    ('templates/_image_upload_modal.html', 252): KIND_WARN,
    ('templates/_image_upload_modal.html', 253): KIND_WARN,
    ('templates/_image_upload_modal.html', 315): KIND_WARN,
    ('templates/_image_upload_modal.html', 429): KIND_WARN,
    # 入库页（2026-11-27 补齐 —— 出货/装柜已清零,入库页还冻着）
    ('templates/inbound-records.html', 1648): KIND_WARN,
    ('templates/inbound-records.html', 1649): KIND_WARN,
    ('templates/inbound-records.html', 2426): KIND_WARN,
    ('templates/inbound-records.html', 2437): KIND_WARN,
}

# ── 消息里的 emoji 要去掉(toast 自带图标,重复反而脏)────────────
# key = (文件, 行号);值 = (实参里要剥掉的前缀, 替换成)
STRIP_LEAD = {
    ('templates/shipping-records.html', 2252): ("'⚖ 单位越界:'", "'单位越界:'"),
    ('templates/loading-orders.html', 1339): ("'⚖ 单位越界:'", "'单位越界:'"),
    ('templates/inbound-records.html', 2307): ("'⚖ 单位越界:'", "'单位越界:'"),
    ('templates/inbound-records.html', 1892): ("'⚖ 单位越界:'", "'单位越界:'"),
    ('templates/_smart_add_modal.html', 1321): ("'⚠️ ' + ", ""),
    ('templates/_smart_add_modal.html', 336): (
        "'✅ OCR 原文已复制到剪贴板'", "'OCR 原文已复制到剪贴板'"),
}


def is_comment_line(line):
    s = line.strip()
    return s.startswith('//') or s.startswith('*') or s.startswith('/*') or s.startswith('<!--')


def find_calls(text, fname='alert'):
    """返回 [(start, end, args_text, line_no)] —— 完整调用范围(不含分号)。"""
    calls = []
    i = 0
    n = len(text)
    while True:
        idx = text.find(fname + '(', i)
        if idx < 0:
            break
        i = idx + 1
        # 前面不能是标识符字符(避免命中 xxxalert( / .alert( 之外的怪东西;
        #  .alert( 其实是合法调用,但本项目没有,统一跳过更安全)
        if idx > 0 and (text[idx - 1].isalnum() or text[idx - 1] in '_$.'):
            continue
        # 所在行是不是注释行
        line_start = text.rfind('\n', 0, idx) + 1
        line_end = text.find('\n', idx)
        if line_end < 0:
            line_end = n
        line = text[line_start:line_end]
        if is_comment_line(line) or any(m in line for m in SKIP_MARKERS):
            continue
        # 括号配对找调用结束
        open_pos = idx + len(fname)
        depth = 0
        j = open_pos
        in_str = None
        while j < n:
            ch = text[j]
            if in_str:
                if ch == '\\':
                    j += 2
                    continue
                if ch == in_str:
                    in_str = None
            else:
                if ch in ('"', "'"):
                    in_str = ch
                elif ch == '(':
                    depth += 1
                elif ch == ')':
                    depth -= 1
                    if depth == 0:
                        break
            j += 1
        if depth != 0:
            print('  ⚠️ %s: 第 %d 行附近括号不配对,跳过' % (fname, text[:idx].count('\n') + 1))
            continue
        args = text[open_pos + 1:j]
        line_no = text[:idx].count('\n') + 1
        calls.append((idx, j + 1, args, line_no))
        i = j + 1
    return calls


def migrate(path, apply_changes):
    full = os.path.join(ROOT, path)
    with open(full, 'r', encoding='utf-8') as f:
        text = f.read()

    calls = find_calls(text, 'alert')
    if not calls:
        print('  %s: 无 alert() 调用' % path)
        return 0

    out = text
    stats = {'error': 0, 'success': 0, 'warn': 0}
    # 从后往前替换,避免行号漂移
    for start, end, args, line_no in reversed(calls):
        key = (path, line_no)
        kind = KIND_OVERRIDE.get(key, KIND_ERROR)
        stats[kind] += 1

        # 去掉消息自带的 emoji(toast 自带图标,重复反而脏)
        strip = STRIP_LEAD.get(key)
        if strip and args.startswith(strip[0]):
            args = strip[1] + args[len(strip[0]):]

        one = ' '.join(args.split())
        if len(one) > 96:
            one = one[:93] + '...'
        print('  %s:%d  [%s] alert(%s)' % (path, line_no, kind, one))
        out = out[:start] + "pageToast(%s, '%s')" % (args, kind) + out[end:]

    if apply_changes:
        with open(full, 'w', encoding='utf-8', newline='') as f:
            f.write(out)
    print('  → %s: %d 处 (error=%d success=%d warn=%d)\n'
          % (path, len(calls), stats['error'], stats['success'], stats['warn']))
    return len(calls)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true', help='真正落盘(默认只报告)')
    args = ap.parse_args()
    total = 0
    for t in TARGETS:
        p = os.path.join(ROOT, t)
        if not os.path.exists(p):
            print('  [跳过] %s 不存在' % t)
            continue
        n = migrate(t, args.apply)
        total += n
        print('  → %s: %d 处\n' % (t, n))
    print('合计 %d 处 alert()%s' % (total, '（已落盘）' if args.apply else '（演练，未落盘）'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
