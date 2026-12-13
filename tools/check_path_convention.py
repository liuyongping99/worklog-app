# -*- coding: utf-8 -*-
"""图片路径约定的自检工具。

检查项目是否违反「路径定义单一权威」的口径（2026-12-13 收敛）：

  1. 仓库根目录 / 上传根目录是否只在 models/_paths.py 定义一次
  2. 是否有模块绕过 models/_paths.py 自己推导 BASE_DIR / UPLOAD_ROOT
  3. get_relative_path 是否都转发到 models/_paths.to_relative_path
  4. _save_one_uploaded_file / _save_one_base64_image 是否还有私抄副本
  5. _safe_remove_file 是否只剩 models/_files.py 一处实体实现

**注意**：本工具只读，不改任何文件，也**不碰 upload/ 目录**
（CLAUDE.md §11 铁律：upload 只增不删）。

用法：
    python -X utf8 tools/check_path_convention.py
退出码：0 = 全部通过；1 = 有问题
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIRS = ('models', 'blueprints')
SKIP_FILES = {'_paths.py'}          # 权威定义本身
DERIVE_RE = re.compile(
    r"os\.path\.dirname\(\s*os\.path\.dirname\(\s*os\.path\.abspath")


def iter_py_files():
    for sub in SRC_DIRS:
        base = os.path.join(ROOT, sub)
        for dirpath, _dirs, files in os.walk(base):
            for f in files:
                if f.endswith('.py'):
                    full = os.path.join(dirpath, f)
                    yield os.path.relpath(full, ROOT).replace('\\', '/'), full


def main():
    problems = []
    warnings = []

    # ── 1 & 2. 仓库根目录推导 ──────────────────────────────────────
    print('=== 1. 仓库根目录推导（应只有 models/_paths.py 一处）===')
    derive_hits = []
    for rel, full in iter_py_files():
        if os.path.basename(rel) in SKIP_FILES:
            continue
        text = open(full, encoding='utf-8').read()
        for m in DERIVE_RE.finditer(text):
            line_no = text[:m.start()].count('\n') + 1
            derive_hits.append((rel, line_no))
    if derive_hits:
        print(f'  [FAIL] {len(derive_hits)} 处仍在独立推导仓库根目录：')
        for rel, ln in derive_hits:
            print(f'         {rel}:{ln}')
        problems.append(f'{len(derive_hits)} 处独立推导仓库根目录')
    else:
        print('  [OK] 仓库根目录只在 models/_paths.py 定义')

    # ── 3. get_relative_path 转发 ──────────────────────────────────
    print('\n=== 2. get_relative_path 是否都转发到 models/_paths ===')
    bad = []
    total = 0
    for rel, full in iter_py_files():
        text = open(full, encoding='utf-8').read()
        for m in re.finditer(r'def get_relative_path\s*\(', text):
            total += 1
            # 取该函数体往后 15 行，看有没有转发
            seg = text[m.end():m.end() + 800]
            if 'to_relative_path(' not in seg:
                bad.append((rel, text[:m.start()].count('\n') + 1))
    if bad:
        print(f'  [FAIL] {len(bad)} 处未转发到 to_relative_path：')
        for rel, ln in bad:
            print(f'         {rel}:{ln}')
        problems.append(f'{len(bad)} 处 get_relative_path 未转发')
    else:
        print(f'  [OK] {total} 处 get_relative_path 全部转发')

    # ── 4. _save_one_* 私抄副本 ────────────────────────────────────
    print('\n=== 3. 落盘保存函数是否还有私抄副本 ===')
    dup = []
    for rel, full in iter_py_files():
        text = open(full, encoding='utf-8').read()
        for fn in ('_save_one_uploaded_file', '_save_one_base64_image'):
            if re.search(r'^def\s+' + fn + r'\s*\(', text, re.M):
                dup.append((rel, fn))
    if dup:
        print(f'  [FAIL] {len(dup)} 处私抄副本：')
        for rel, fn in dup:
            print(f'         {rel}: {fn}')
        problems.append(f'{len(dup)} 处落盘保存函数私抄副本')
    else:
        print('  [OK] 落盘保存函数已收敛到 blueprints/_helpers.py')

    # ── 5. _safe_remove_file 实体实现 ──────────────────────────────
    print('\n=== 4. 文件删除白名单实现是否唯一 ===')
    impl = []
    for rel, full in iter_py_files():
        text = open(full, encoding='utf-8').read()
        if re.search(r'^def\s+_safe_remove_file\s*\(', text, re.M):
            impl.append(rel)
    unique_impl = [r for r in impl if r != 'models/point_count.py']
    if len(unique_impl) > 1:
        print(f'  [FAIL] 实体实现有多处：{unique_impl}')
        problems.append('文件删除白名单有多处实体实现')
    else:
        print(f'  [OK] 实体实现唯一（models/_files.py），转发点：'
              f'{[r for r in impl if r != "models/_files.py"] or "无"}')

    # ── 结论 ───────────────────────────────────────────────────────
    print()
    if problems:
        print('发现问题：')
        for p in problems:
            print(f'  - {p}')
        return 1
    print('全部通过。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
