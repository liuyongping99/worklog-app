# -*- coding: utf-8 -*-
"""代码规模统计（按层分目录 · 排除第三方/产物/缓存）。

同时给出「初始 commit → HEAD → 工作区」的增量，用来判断这轮开发的体量。

用法:
    python tools/count_code_scale.py
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 目录 -> (显示名, 是否计入业务代码)
GROUPS = [
    ('blueprints', '蓝图 blueprints', True),
    ('models', '模型 models', True),
    ('templates', '模板 templates', True),
    ('static', '静态 static', True),
    ('tests', '测试 tests', False),
    ('tools', '工具 tools', False),
    ('docs', '文档 docs', False),
]

EXCLUDE_DIRS = {
    '__pycache__', '.git', 'node_modules', 'upload', 'log',
    'static/vendor', '.pytest_cache', '.claude', '.superpowers',
    'instance', '.workbuddy', 'tests/regression',
}

EXTS = {'.py', '.html', '.js', '.css', '.md', '.sql', '.json', '.ps1', '.bat', '.yml', '.yaml'}


def count_lines(path):
    n = 0
    with open(path, 'r', encoding='utf-8', errors='ignore') as f:
        for line in f:
            n += 1
    return n


def walk(rel_dir):
    """产出 (相对路径, 行数) —— 排除第三方与产物。"""
    out = []
    base = os.path.join(ROOT, rel_dir) if rel_dir else ROOT
    if not os.path.isdir(base):
        return out
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS
                       and not d.startswith('.')]
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext not in EXTS:
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, ROOT).replace('\\', '/')
            if any(rel.startswith(x + '/') or rel == x for x in EXCLUDE_DIRS):
                continue
            try:
                out.append((rel, count_lines(full)))
            except OSError:
                pass
    return out


def git_lines(rev):
    """某个 commit 的受管文本文件行数 —— 用 cat-file --batch 一次读完,别逐文件 git show。"""
    try:
        names = subprocess.run(
            ['git', 'ls-tree', '-r', '--name-only', rev],
            cwd=ROOT, capture_output=True, text=True, timeout=180,
        ).stdout.splitlines()
    except Exception:
        return None
    keep = []
    for n in names:
        if n.startswith(tuple(EXCLUDE_DIRS)) or '/vendor/' in n or n.startswith('.'):
            continue
        if os.path.splitext(n)[1].lower() not in EXTS:
            continue
        keep.append(n)
    if not keep:
        return 0
    proc = subprocess.run(
        ['git', 'cat-file', '--batch'],
        cwd=ROOT, input=('\n'.join(rev + ':' + n for n in keep) + '\n').encode(),
        capture_output=True, timeout=300,
    )
    out = proc.stdout
    total = 0
    pos = 0
    for n in keep:
        nl = out.find(b'\n', pos)          # 头部 "<sha> <type> <size>"
        if nl < 0:
            break
        size = int(out[pos:nl].split()[2])
        body = out[nl + 1:nl + 1 + size]
        total += body.count(b'\n')
        pos = nl + 1 + size + 1            # +1 = body 后的换行
    return total


def main():
    print("=" * 74)
    print("丰源工作台 · 代码规模（按层）")
    print("=" * 74)
    groups = []
    biz_total = 0
    all_total = 0
    file_count = 0
    for rel, label, is_biz in GROUPS:
        files = walk(rel)
        lines = sum(n for _, n in files)
        groups.append((label, len(files), lines, is_biz))
        file_count += len(files)
        all_total += lines
        if is_biz:
            biz_total += lines
    # 根目录散装 py / md
    root_files = []
    for fn in os.listdir(ROOT):
        p = os.path.join(ROOT, fn)
        if not os.path.isfile(p):
            continue
        if os.path.splitext(fn)[1].lower() not in EXTS:
            continue
        if fn.startswith('.') or fn in ('CLAUDE.md', '开发说明README.MD'):
            if fn in ('CLAUDE.md', '开发说明README.MD'):
                root_files.append((fn, count_lines(p)))
            continue
        root_files.append((fn, count_lines(p)))
    root_lines = sum(n for _, n in root_files)
    all_total += root_lines
    file_count += len(root_files)

    print()
    print("%-26s %8s %10s" % ("层", "文件数", "行数"))
    print("-" * 74)
    for label, nf, lines, _ in groups:
        print("%-26s %8d %10s" % (label, nf, "{:,}".format(lines)))
    print("%-26s %8d %10s" % ("根目录(app/README/CLAUDE)", len(root_files), "{:,}".format(root_lines)))
    print("-" * 74)
    print("%-26s %8d %10s" % ("合计", file_count, "{:,}".format(all_total)))
    print()
    print("  其中 **业务代码**（蓝图+模型+模板+静态）= %s 行" % "{:,}".format(biz_total))
    print("  其中  测试 + 工具 + 文档               = %s 行" % "{:,}".format(all_total - biz_total))
    print()

    # 增量
    print("=" * 74)
    print("增量（git 口径 · 全部受管文本文件）")
    print("=" * 74)
    revs = [('初始 commit', 'c7d6927'), ('阶段 9 提交', 'fda0054'), ('HEAD', 'HEAD')]
    for label, rev in revs:
        n = git_lines(rev)
        if n is not None:
            print("  %-14s %-10s %s 行" % (label, rev[:8], "{:,}".format(n)))
    print()
    return 0


if __name__ == '__main__':
    sys.exit(main())
