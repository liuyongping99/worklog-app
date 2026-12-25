# -*- coding: utf-8 -*-
"""全站「原生弹框」守门体检（2026-11-28 新增，长期守门）。

为什么必须守：
    原生 `alert()` / `confirm()` / `prompt()` 是**同步阻塞**的 —— JS 停在那一行不动，
    整个渲染进程就没法响应任何输入。阶段 8 实测：在嵌入式浏览器里点一下「删除」
    直接超时 275 秒，页面彻底卡死，连 `reload` 都超时（服务端 API 却一直 200，
    极易误判成后端挂了）。详见 `CLAUDE.md` 踩坑点 §35。

    正确替代（全站唯一实现，在 `static/js/common.js`）：
      - `pageToast(msg, kind)`        轻提示，kind ∈ error/success/warn/info
      - `confirmDialog(msg, cb, opts)` 页内二次确认，基于原生 `<dialog>`

扫哪些地方：
    `templates/**/*.html` + `static/js/**/*.js`（**排除 `static/vendor/`** 第三方库）
    扫之前先剥掉注释（JS 的 `//` 与 `/* */`、HTML 的 `<!-- -->`），
    否则文档里写的 `alert(` 示例会被误判成真调用。

判定规则：
    只认「独立调用」：`alert(` / `confirm(` / `prompt(` 前面不能是标识符字符或 `.`。
    → `confirmDialog(` / `pageToast(` / `myAlert(` 都不会被误判。

用法：
    python tools/check_native_dialogs.py              # 全站体检
    python tools/check_native_dialogs.py --verbose    # 逐行打印命中位置
退出码：0 = 全站干净；1 = 有原生弹框残留
"""
import argparse
import os
import re
import sys
from pathlib import Path

# 守门脚本输出适配：中文 Windows 控制台默认 GBK，emoji 会抛 UnicodeEncodeError。
# 详见 tools/_console.py 的说明（CI 靠 PYTHONIOENCODING 规避，本机裸跑要自己兜）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _console import setup_console  # noqa: E402

setup_console()

ROOT = Path(__file__).resolve().parent.parent

SCAN_DIRS = [
    (ROOT / 'templates', '.html'),
    (ROOT / 'static' / 'js', '.js'),
]
# 第三方库不管（opencv.js 等自带大量 alert 调试代码）
SKIP_PARTS = {'vendor', 'node_modules', '__pycache__'}

# 独立调用：前面不是标识符字符 / 数字 / `.`
NATIVE_RE = re.compile(r'(?<![A-Za-z0-9_$.])(alert|confirm|prompt)\s*\(')

JS_LINE_COMMENT = re.compile(r'(?<![:/])//[^\n]*')
JS_BLOCK_COMMENT = re.compile(r'/\*.*?\*/', re.S)
HTML_COMMENT = re.compile(r'<!--.*?-->', re.S)


def _strip_comments(text, suffix):
    if suffix == '.js':
        text = JS_BLOCK_COMMENT.sub(' ', text)
        text = JS_LINE_COMMENT.sub(' ', text)
    elif suffix == '.html':
        # HTML 注释里可能藏着整段 <script>，整段剥掉最省事
        text = HTML_COMMENT.sub(' ', text)
        # ⚠️ .html 里也常有内联 <script>，里面的 `// 注释` 同样会误报
        #    （例：shipping-records.html 里写着「绝不退回原生 alert()」的注释）
        #    → 连 JS 注释一起剥。
        #    `(?<![:/])` 是为了别把 `https://` `//cdn...` 当成注释起点。
        text = JS_BLOCK_COMMENT.sub(' ', text)
        text = JS_LINE_COMMENT.sub(' ', text)
    return text


def _scan_file(path):
    try:
        raw = path.read_text(encoding='utf-8')
    except UnicodeDecodeError:
        raw = path.read_text(encoding='utf-8', errors='ignore')
    text = _strip_comments(raw, path.suffix)
    hits = []
    for lineno, line in enumerate(text.split('\n'), 1):
        for m in NATIVE_RE.finditer(line):
            hits.append((lineno, m.group(1), line.strip()[:120]))
    return hits


def _iter_files():
    for base, suffix in SCAN_DIRS:
        if not base.exists():
            continue
        for p in sorted(base.rglob('*' + suffix)):
            if any(part in SKIP_PARTS for part in p.parts):
                continue
            yield p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--verbose', action='store_true', help='逐行打印命中位置')
    args = ap.parse_args()

    total = 0
    offenders = []
    scanned = 0
    for path in _iter_files():
        scanned += 1
        hits = _scan_file(path)
        if not hits:
            continue
        rel = path.relative_to(ROOT).as_posix()
        offenders.append((rel, hits))
        total += len(hits)
        print('❌ %s : %d 处' % (rel, len(hits)))
        if args.verbose:
            for lineno, kind, snippet in hits:
                print('     L%-5d %s(  |  %s' % (lineno, kind, snippet))

    print('\n扫描 %d 个文件，原生弹框命中 **%d 处**' % (scanned, total))
    if total:
        print('→ 替代方案：`pageToast(msg, kind)` / `confirmDialog(msg, cb, {danger:true})`')
        print('   （都在 static/js/common.js 里；详见 CLAUDE.md 踩坑点 §35（现 docs/guide/关键实现细节.md §45）/ §14）')
        return 1
    print('✅ 全站无原生 alert() / confirm() / prompt()')
    return 0


if __name__ == '__main__':
    sys.exit(main())
