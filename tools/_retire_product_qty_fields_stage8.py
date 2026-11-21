# -*- coding: utf-8 -*-
"""阶段 8 · 一次性脚本：把 `stock_quantity` / `aux_quantity` 从**建档脚本**里退役。

背景（阶段 8 · 任务 8.8）：
    `product` 表不再存任何数量。数量只有一个真来源：`product_stock`（当前余额）
    + `stock_ledger`（流水）。这两个「期初数」字段在**库里保留不用**
    （用户 2026-11-21 决定不 DROP COLUMN，留作回滚退路），
    但业务代码一律不读不写 —— 建档脚本也一样。

做法（机械变换 + 强校验，**不手改**）：
    1. INSERT 的列清单里去掉这两列
    2. VALUES 的 ? 数量同步减 2
    3. 值元组里同步删掉对应位置的 2 个元素
    4. 读回校验里对这两列的断言/打印/查询一并去掉
    5. 改完断言「列数 == ? 数 == 元组长度」，不满足就**跳过并报告**（不硬改）

用法：
    python tools\\_retire_product_qty_fields_stage8.py            # 演练(默认,只报告)
    python tools\\_retire_product_qty_fields_stage8.py --apply    # 真改

⚠️ 改完会逐个 py_compile + 临时库试插自检，见文件末尾。
"""
import argparse
import io
import os
import py_compile
import re
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, 'tools')
TARGETS = ('stock_quantity', 'aux_quantity')

# 扫描范围排除：本工具自身、通用转换器（列名来自 dump，不硬编码）、
# 以及 _tmp_ 开头的临时调查脚本（阶段末清理）
SKIP_FILES = {
    '_retire_product_qty_fields_stage8.py',
    'mysql_to_sqlite.py',
}

# ── 文本工具 ────────────────────────────────────────────────────────────
_PAT_INS = re.compile(r'INSERT\s+INTO\s+product\b\s*', re.I)


def _balanced(src, i):
    """src[i] 必须是 '('；返回配对右括号的下标。**跳过字符串字面量**。"""
    assert src[i] == '('
    depth = 0
    j = i
    in_str = None
    while j < len(src):
        ch = src[j]
        if in_str:
            if ch == '\\':
                j += 2
                continue
            if ch == in_str:
                in_str = None
            j += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            j += 1
            continue
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth == 0:
                return j
        j += 1
    raise ValueError('括号不配对')


def _split_top_level(s):
    """把元组内部文本按顶层逗号切成 [(start, end), ...]（含首尾空白）。"""
    spans = []
    depth = 0
    i = 0
    start = 0
    in_str = None
    while i < len(s):
        ch = s[i]
        if in_str:
            if ch == '\\':
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            i += 1
            continue
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth -= 1
        elif ch == ',' and depth == 0:
            spans.append((start, i))
            start = i + 1
        i += 1
    spans.append((start, len(s)))
    return spans


def _strip_quotes(tok):
    t = tok.strip()
    while len(t) >= 2 and t[0] in ('"', "'") and t[-1] == t[0]:
        t = t[1:-1]
    return t.strip()


def _list_names(blob):
    """列清单里的列名（按顺序）。

    ⚠️ 列清单是**字符串字面量拼接**出来的，片段边界会带半个引号
       （`' model, ' ' barcode'`），所以不能用 split(',') + strip 引号 ——
       用「只取标识符」的正则最稳：列名里不会出现别的单词。
    """
    return re.findall(r'[A-Za-z_][A-Za-z0-9_]*', blob)


def _remove_names_from_list(blob, names):
    """从列清单文本里删掉若干列名（连带分隔符），保留原排版。"""
    out = blob
    for nm in names:
        m = re.search(r'\b' + re.escape(nm) + r'\b', out)
        if not m:
            continue
        a, b = m.start(), m.end()
        j = b
        while j < len(out) and out[j] in ' \t\r\n':
            j += 1
        if j < len(out) and out[j] == ',':
            j += 1
            while j < len(out) and out[j] in ' \t':
                j += 1
            out = out[:a] + out[j:]
        else:
            k = a
            while k > 0 and out[k - 1] in ' \t\r\n':
                k -= 1
            if k > 0 and out[k - 1] == ',':
                out = out[:k - 1] + out[a:]
            else:
                out = out[:a] + out[b:]
    return out


def _remove_elements(content, idxs):
    """从元组内部文本里删掉若干顶层元素(保留原排版)。"""
    spans = _split_top_level(content)
    out = content
    for i in sorted(idxs, reverse=True):
        a, b = spans[i]
        j = b
        while j < len(out) and out[j] in ' \t\r\n':
            j += 1
        if j < len(out) and out[j] == ',':
            out = out[:a] + out[j + 1:]
            continue
        k = a
        while k > 0 and out[k - 1] in ' \t\r\n':
            k -= 1
        if k > 0 and out[k - 1] == ',':
            out = out[:k - 1] + out[a:]
        else:
            out = out[:a] + out[b:]
    return out


def _iter_insert_blocks(src, require_targets=True):
    """逐个产出 INSERT INTO product 块 (cols_span, cols, vals_span, nq)。

    require_targets=True  : 只产出列清单含 stock_quantity/aux_quantity 的块（改造前定位）
    require_targets=False : 不管列清单有没有目标列都产出（**改完后校验用**）
    """
    for m in _PAT_INS.finditer(src):
        try:
            i = src.find('(', m.end())
            if i < 0:
                continue
            j = _balanced(src, i)
            blob = src[i + 1:j]
            cols = _list_names(blob)
            if require_targets and not ({'stock_quantity', 'aux_quantity'} & set(cols)):
                continue
            tail = src[j + 1:j + 500]
            mv = re.search(r'VALUES\s*\(', tail, re.I)
            if not mv:
                continue
            vopen = j + 1 + mv.end() - 1
            vclose = _balanced(src, vopen)
            vals = src[vopen + 1:vclose]
            yield (i, j), cols, (vopen, vclose), vals.count('?')
        except ValueError:
            continue


def _find_insert_block(src, require_targets=True):
    """返回 (cols_span, cols, vals_span, nq) —— 第一个目标 INSERT。"""
    for blk in _iter_insert_blocks(src, require_targets):
        return blk
    return None


def _find_values_tuple(src, cols, sql_var, vals_span=None):
    """找值元组：返回 (span, 元素数)。找不到返回 None。

    支持三种形态：
      A. `def values(r): ... return (...)`      —— 函数里直接返回元组
      B. `cur.execute(SQL, (a, b, c))`          —— 元组字面量跟在 SQL 变量后
      C. `cur.execute('INSERT ...', (a, b, c))`  —— **内联** SQL 字面量 + 元组
    形态 A 有多个同名变体（values / ins_values / up_values）时，
    按「元素数 == 列数」挑出跟 INSERT 对应的那个。
    """
    ncol = len(cols)
    # 形态 A：所有 `def <任意>values(` 里返回元组、且元素数 == 列数的那个
    for m in re.finditer(r'def\s+\w*values\s*\(', src):
        rm = re.search(r'\breturn\s*\(', src[m.end():])
        if not rm:
            continue
        try:
            i = m.end() + rm.end() - 1
            j = _balanced(src, i)
        except ValueError:
            continue
        content = src[i + 1:j]
        spans = _split_top_level(content)
        n = len([s for s in spans if content[s[0]:s[1]].strip()])
        if n == ncol:
            return (i, j), n
    # 形态 B：execute(SQL, (...))
    for em in re.finditer(r'\.execute\s*\(', src):
        i = em.end()
        mm = re.match(r'\s*' + re.escape(sql_var) + r'\s*,\s*', src[i:])
        if not mm:
            continue
        k = i + mm.end()
        while k < len(src) and src[k] in ' \t\r\n':
            k += 1
        if k >= len(src) or src[k] != '(':
            continue
        try:
            j = _balanced(src, k)
        except ValueError:
            continue
        content = src[k + 1:j]
        spans = _split_top_level(content)
        n = len([s for s in spans if content[s[0]:s[1]].strip()])
        if n == ncol:
            return (k, j), n
    # 形态 C：内联 SQL 字面量 → 字面量结束后紧跟 ",("
    if vals_span:
        cm = re.compile(r"['\"]\s*,\s*\(").search(src, vals_span[1])
        if cm:
            k = cm.end() - 1
            try:
                j = _balanced(src, k)
            except ValueError:
                return None
            content = src[k + 1:j]
            spans = _split_top_level(content)
            n = len([s for s in spans if content[s[0]:s[1]].strip()])
            if n == ncol:
                return (k, j), n
    return None


def _sql_var_name(src, cols_span):
    """INSERT 语句赋给了哪个变量（INSERT_SQL / SQL）。"""
    head = src[:cols_span[0]]
    m = None
    for m in re.finditer(r'([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\(?\s*[\'"]?\s*INSERT\s+INTO\s+product',
                         head, re.I):
        pass
    if m:
        return m.group(1)
    return 'SQL'


# ── 读回校验清理 ────────────────────────────────────────────────────────
def _drop_stock_assert_block(src):
    """删掉「校验 stock_quantity 的 if/elif 语句块」。

    ⚠️ **必须行式处理**：正则版 `(?:[ \t]+[^\\r\\n]*\\r?\\n)*?` 在「文件里有
       `if stock is None:` 但后面没有 stock_quantity 断言」时会指数级回溯
       （实测卡死 20 秒+）。行式是 O(n) 且行为可预测。

    只删**语句体里含 stock_quantity** 的 if 语句 ——
    「校验源数据」的同名块（`if stock is None: if auxq is not None: fail(...)`）
    与数据库无关，要留着（那是脚本对自己读到的图片数据的自检），
    它里面没有 `stock_quantity` 字样，自然不会被误删。
    """
    lines = src.split('\n')
    out = []
    i = 0
    removed = 0
    while i < len(lines):
        ln = lines[i]
        m = re.match(r'([ \t]*)if\s+.*:\s*$', ln)
        if not m:
            out.append(ln)
            i += 1
            continue
        ind = len(m.group(1))
        j = i + 1
        body = [ln]
        # 收集 if 的语句体(缩进 > ind 的行)
        while j < len(lines):
            nxt = lines[j]
            if not nxt.strip():
                body.append(nxt)
                j += 1
                continue
            cur = len(nxt) - len(nxt.lstrip())
            if cur > ind:
                body.append(nxt)
                j += 1
                continue
            break
        # elif / else 续行(同缩进)
        if j < len(lines) and re.match(r'[ \t]*(elif|else)\b', lines[j]):
            body.append(lines[j])
            j += 1
            while j < len(lines):
                nxt = lines[j]
                if not nxt.strip() or (len(nxt) - len(nxt.lstrip())) > ind:
                    body.append(nxt)
                    j += 1
                    continue
                break
        text = '\n'.join(body)
        if 'stock_quantity' in text:
            removed += 1
            i = j
            continue
        out.extend(body)
        i = j
    return '\n'.join(out), removed


def _clean_readback(src):
    """去掉读回校验里对两列的断言/打印/查询。返回 (新文本, 改了几处)。"""
    n = 0

    # (a) 字段校验元组里的 ('aux_quantity', X) / ('stock_quantity', X)
    for fld in TARGETS:
        pat = re.compile(r"\(\s*'" + fld + r"'\s*,[^()]*?\)\s*,\s*", re.S)
        src, k = pat.subn('', src)
        n += k
    # 形如 ('aux_quantity', auxq) 出现在元组末尾(没有尾逗号)的情况
    for fld in TARGETS:
        pat = re.compile(r",\s*\(\s*'" + fld + r"'\s*,[^()]*?\)\s*", re.S)
        src, k = pat.subn('', src)
        n += k

    # (b) stock_quantity 的 if/elif 断言块（行式，避免正则回溯爆炸）
    src, k = _drop_stock_assert_block(src)
    n += k

    # (c) 打印 / 取值里的 g['stock_quantity']、x['stock_quantity']、repr(x['aux_quantity'])
    pat = re.compile(r"repr\(\s*\w+\[\s*'aux_quantity'\s*\]\s*\)")
    src, k = pat.subn("'(retired)'", src)
    n += k
    pat = re.compile(r"(\w+)\[\s*'stock_quantity'\s*\]")
    src, k = pat.subn(r"'(retired)'", src)
    n += k
    pat = re.compile(r"(\w+)\[\s*'aux_quantity'\s*\]")
    src, k = pat.subn(r"'(retired)'", src)
    n += k

    # (d) 读回 SELECT 列表里的两列
    pat = re.compile(r'\bstock_quantity\s*,\s*', re.I)
    src, k = pat.subn('', src)
    n += k
    pat = re.compile(r',\s*aux_quantity\b', re.I)
    src, k = pat.subn('', src)
    n += k
    pat = re.compile(r'\baux_quantity\s*,\s*', re.I)
    src, k = pat.subn('', src)
    n += k

    # (e) typeof(stock_quantity) 之类
    src = src.replace("typeof(stock_quantity)", "typeof(NULL)")
    src = src.replace("typeof(aux_quantity)", "typeof(NULL)")

    return src, n


def _fix_docstrings(src):
    """文档字符串里「库存数量->stock_quantity」这类映射说明改成「已退役」。

    ⚠️ **必须在 `_clean_readback()` 之前跑** —— 否则那两条正则
       (`\\bstock_quantity\\s*,\\s*`) 会把文档里的字段名也吃掉，
       把一句话拼成「库存数量->辅助数量->预设售价…」这种鬼话。
    """
    out = src
    out = out.replace('库存数量->stock_quantity, 辅助数量->aux_quantity,',
                      '库存数量/辅助数量->【阶段 8 已退役,不写入】,')
    out = out.replace('库存数量->stock_quantity,',
                      '库存数量->【阶段 8 已退役,不写入】,')
    out = out.replace('辅助数量->aux_quantity,',
                      '辅助数量->【阶段 8 已退役,不写入】,')
    out = out.replace('库存数量->stock_quantity',
                      '库存数量->【阶段 8 已退役,不写入】')
    out = out.replace('辅助数量->aux_quantity',
                      '辅助数量->【阶段 8 已退役,不写入】')
    return out


# ── 主变换 ──────────────────────────────────────────────────────────────
def transform(src):
    """返回 (新文本, 说明列表)。失败抛 ValueError。

    ⚠️ 一个文件里可能有多处 `INSERT INTO product`（**内联** SQL 的脚本：
       内存副本演练一次、生产写入一次）—— 必须**逐块**处理，
       只改第一处会让第二处的 ? 数与列数对不上 → 脚本跑到生产写入就炸。
    """
    notes = []
    nblocks = 0
    for _round in range(10):
        blk = _find_insert_block(src)
        if not blk:
            break
        cols_span, cols, vals_span, nq = blk

        # 被删的列在原列清单里的下标（VALUES 的 ? 与列一一对应）
        drop_idx = [i for i, c in enumerate(cols) if c in TARGETS]
        if len(drop_idx) != 2:
            raise ValueError('目标列数量异常: %d (cols=%s)' % (len(drop_idx), cols))

        # 1) 列清单里去掉这两列
        blob = src[cols_span[0] + 1:cols_span[1]]
        new_blob = _remove_names_from_list(blob, TARGETS)
        src = src[:cols_span[0] + 1] + new_blob + src[cols_span[1]:]
        delta = len(blob) - len(new_blob)
        vals_span = (vals_span[0] - delta, vals_span[1] - delta)

        # 2) VALUES 的 ? 同步减 2（? 与原列一一对应 → 删同下标的那两个）
        #    ⚠️ 不能只删 '?' 字符 —— 会留下空槽位 `?,?,?,,?`。要连分隔符一起删。
        vals = src[vals_span[0] + 1:vals_span[1]]
        vspans = _split_top_level(vals)
        velems = [s for s in vspans if vals[s[0]:s[1]].strip()]
        if len(velems) != len(cols):
            raise ValueError('VALUES 元素数 %d != 列数 %d' % (len(velems), len(cols)))
        newvals = _remove_elements(vals, drop_idx)
        src = src[:vals_span[0] + 1] + newvals + src[vals_span[1]:]
        # ⚠️ 删了 2 个元素后 VALUES 区域变短 —— vals_span 必须同步平移，
        #    否则下一步找值元组时会从错的位置开始找（形态 C 直接找不到）。
        delta2 = len(vals) - len(newvals)
        vals_span = (vals_span[0], vals_span[1] - delta2)

        # 3) 值元组里删对应位置的元素
        sql_var = _sql_var_name(src, cols_span)
        vt = _find_values_tuple(src, cols, sql_var, vals_span)
        if not vt:
            raise ValueError('找不到值元组')
        vspan, nelem = vt
        if nelem != len(cols):
            raise ValueError('值元组元素数 %d != 列数 %d' % (nelem, len(cols)))
        content = src[vspan[0] + 1:vspan[1]]
        newcontent = _remove_elements(content, drop_idx)
        src = src[:vspan[0] + 1] + newcontent + src[vspan[1]:]
        nblocks += 1
    else:
        raise ValueError('INSERT 块处理超过 10 轮，疑似死循环')

    if nblocks == 0:
        raise ValueError('没有可改的 INSERT 块')
    notes.append('INSERT 块 %d 个: 列/?/元组 各减 2' % nblocks)

    # 4) 读回校验清理（全文一次）
    src, k = _clean_readback(src)
    notes.append('读回清理 %d 处' % k)
    src = _fix_docstrings(src)
    return src, notes


def _verify_file(path, before_cols):
    """改完自检：列数 == ? 数 == 元组长度；能编译；能在临时库插进去。

    ⚠️ 用 require_targets=False 找块 —— 改完后列清单里已经没有目标列，
       若还用 True 会「改后找不到 INSERT」全量误报（已踩过一次）。
    """
    errs = []
    src = io.open(path, encoding='utf-8', errors='replace').read()
    try:
        py_compile.compile(path, doraise=True, cfile=os.path.join(
            tempfile.gettempdir(), '_stage8_check.pyc'))
    except py_compile.PyCompileError as e:
        errs.append('编译失败: %s' % e)
        return errs, None

    blocks = list(_iter_insert_blocks(src, require_targets=False))
    if not blocks:
        errs.append('改后找不到 INSERT')
        return errs, None
    shape = None
    for cols_span, cols, vals_span, nq in blocks:
        sql_var = _sql_var_name(src, cols_span)
        vt = _find_values_tuple(src, cols, sql_var, vals_span)
        if not vt:
            errs.append('改后找不到值元组（列数 %d）' % len(cols))
            continue
        vspan, nelem = vt
        if not (len(cols) == nq == nelem):
            errs.append('列数 %d / ? %d / 元组 %d 不一致' % (len(cols), nq, nelem))
        for t in TARGETS:
            if t in cols:
                errs.append('列清单里还有 %s' % t)
        shape = (len(cols), nq, nelem)
        # 临时库试插
        try:
            conn = sqlite3.connect(':memory:')
            decl = list(cols)
            if 'product_id' not in decl:
                decl = ['product_id INTEGER PRIMARY KEY'] + decl
            conn.execute('CREATE TABLE product (%s)' % ', '.join(decl))
            sql = 'INSERT INTO product (%s) VALUES (%s)' % (
                ', '.join(cols), ', '.join('?' * len(cols)))
            conn.execute(sql, tuple(range(len(cols))))
            conn.close()
        except sqlite3.Error as e:
            errs.append('临时库试插失败: %s' % e)
    return errs, shape


def _verify_only():
    """校验模式：扫 tools/ 下所有含 INSERT INTO product 的脚本。

    检查项：
      ① 能编译
      ② 每个 INSERT 块：列数 == ? 数 == 值元组长度
      ③ 列清单里没有 stock_quantity / aux_quantity
      ④ 临时库试插成功
      ⑤ 报告文件里残留的退役列名（行号 + 文本），供人工确认是否只剩注释
    """
    ok = bad = 0
    residual = []
    for fn in sorted(os.listdir(TOOLS)):
        if not fn.endswith('.py'):
            continue
        if fn in SKIP_FILES or fn.startswith('_tmp_'):
            continue
        p = os.path.join(TOOLS, fn)
        src = io.open(p, encoding='utf-8', errors='replace').read()
        if 'INSERT INTO product' not in src and 'INSERT\n' not in src:
            continue
        blocks = list(_iter_insert_blocks(src, require_targets=False))
        if not blocks:
            continue
        errs, shape = _verify_file(p, None)
        if errs:
            bad += 1
            print('  FAIL %-46s %s' % (fn, '; '.join(errs)))
        else:
            ok += 1
            print('  OK   %-46s 块数=%d 列/?/元组=%s' % (fn, len(blocks), shape))
        for i, line in enumerate(src.split('\n'), 1):
            for t in TARGETS:
                if t in line:
                    residual.append((fn, i, t, line.strip()))
    print()
    print('校验通过: %d   失败: %d' % (ok, bad))
    if residual:
        print()
        print('残留退役列名 %d 处：' % len(residual))
        for fn, i, t, line in residual:
            print('   %s:%d  [%s]  %s' % (fn, i, t, line[:110]))
    return 0 if bad == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--verify-only', action='store_true',
                    help='只校验已改造过的脚本（不改文件）')
    args = ap.parse_args()

    if args.verify_only:
        return _verify_only()

    files = []
    for fn in sorted(os.listdir(TOOLS)):
        if not fn.endswith('.py'):
            continue
        p = os.path.join(TOOLS, fn)
        src = io.open(p, encoding='utf-8', errors='replace').read()
        if 'INSERT INTO product' not in src and 'INSERT\n' not in src:
            continue
        blk = _find_insert_block(src)
        if not blk:
            continue
        files.append((fn, p, src))
    print('候选脚本（含目标列的 INSERT）: %d 个' % len(files))
    print()

    ok = skip = 0
    reports = []
    for fn, p, src in files:
        try:
            new, notes = transform(src)
        except Exception as e:
            skip += 1
            reports.append((fn, 'SKIP', str(e)))
            print('  SKIP %-46s %s' % (fn, e))
            continue
        if new == src:
            skip += 1
            reports.append((fn, 'SKIP', '无变化'))
            print('  SKIP %-46s 无变化' % fn)
            continue
        if not args.apply:
            ok += 1
            reports.append((fn, 'DRY', '; '.join(notes)))
            print('  DRY  %-46s %s' % (fn, '; '.join(notes)))
            continue
        # 写回 + 自检
        with io.open(p, 'w', encoding='utf-8', newline='') as f:
            f.write(new)
        errs, shape = _verify_file(p, None)
        if errs:
            skip += 1
            reports.append((fn, 'FAIL', '; '.join(errs)))
            print('  FAIL %-46s %s' % (fn, '; '.join(errs)))
        else:
            ok += 1
            reports.append((fn, 'OK', '; '.join(notes) + ' | 列/?/元组=%s' % (shape,)))
            print('  OK   %-46s %s | 列/?/元组=%s' % (fn, '; '.join(notes), shape))

    print()
    print('可改: %d   跳过/失败: %d' % (ok, skip))
    if not args.apply:
        print('⚠️ 演练模式，未落库。真改: python tools\\_retire_product_qty_fields_stage8.py --apply')
    return 0


if __name__ == '__main__':
    sys.exit(main())
