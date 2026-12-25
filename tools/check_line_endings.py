# -*- coding: utf-8 -*-
"""行尾卫生守门：blob 里不许有 CR，工作区里不许有双 CR。

为什么需要这道闸门
------------------
2026-12-16 的 commit 1cbba00 把 `static/css/mobile.css` 整体重写成了
**双 CR**（`\\r\\r\\n`）。CI 的 `git diff --check` 会把 CR 判成行尾空白，
于是此后**任何改动该文件的提交**都会让 L1 静态闸门「diff 卫生」步必红 ——
2026-12-15 10:45 → 12-16 18:12 连续 7 次 L1 红灯就是这么来的。

双 CR 的成因几乎都是同一类代码：把已经是 CRLF 的内容再 `replace('\\n', '\\r\\n')` 一遍。
工作区在 Windows 上是 CRLF（`core.autocrlf=true`），所以**任何对工作区文本做
朴素 LF→CRLF 替换的脚本都会把它写成双 CR**。这类 bug 静默、且污染整个文件。

本脚本查两件事
--------------
1. **blob 层（进仓库的内容）**：跟踪的文本文件里**不允许出现任何 CR 字节**。
   仓库策略是 `.gitattributes` 的 `* text=auto` → blob 一律 LF；
   一旦看到 CR，说明要么归一漏了，要么有脚本绕过了 git 的 filter 直接写 blob。
2. **工作区层（还没提交的内容）**：不允许出现 `\\r\\r\\n`（双 CR）。
   单 CR 在 Windows 工作区是**正常的**（autocrlf 落地），不能误报。

用法
----
    python tools/check_line_endings.py            # 有问题则退出码 1
    python tools/check_line_endings.py --quiet    # 只输出问题，不输出统计

CI：挂在 L1 静态闸门（见 .github/workflows/l1-static.yml）。
"""
import argparse
import os
import subprocess
import sys

# 守门脚本输出适配：中文 Windows 控制台默认 GBK，emoji 会抛 UnicodeEncodeError。
# 详见 tools/_console.py 的说明（CI 靠 PYTHONIOENCODING 规避，本机裸跑要自己兜）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _console import setup_console  # noqa: E402

setup_console()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 参与检查的文本扩展名（二进制与图片不在此列）
TEXT_EXT = (
    '.py', '.css', '.js', '.html', '.md', '.yml', '.yaml', '.txt', '.json',
    '.ps1', '.bat', '.ini', '.cfg', '.sql', '.sh', '.yml.tpl',
)


def tracked_text_files():
    """跟踪的文本文件（相对仓库根，正斜杠）。

    ⚠️ 2026-12-23 修：原来用 `git ls-files`（text=True）取路径，而 git 默认
    `core.quotepath=true` 会把**非 ASCII 路径用引号包住 + 八进制转义**
    （`"docs/guide/\\345\\205\\263..."`）。带引号的字符串 `endswith('.md')` 恒为假，
    于是**所有中文名文件被整批漏检** —— 实测 678 个跟踪文件里 33 个文本文件
    （含 `docs/guide/关键实现细节.md`）从来没被这道闸门看过，
    而该文件当时**已带着 733 行双 CR 提交进仓库**。
    改用 `-z` 拿裸路径（NUL 分隔，不加引号不转义）。
    """
    out = subprocess.run(['git', '-C', ROOT, 'ls-files', '-z'],
                         capture_output=True).stdout
    files = []
    for raw in out.split(b'\x00'):
        if not raw:
            continue
        f = raw.decode('utf-8', errors='replace')
        low = f.lower()
        if low.endswith(TEXT_EXT) or low.endswith('.yml.tpl'):
            files.append(f)
    return files


def read_blobs(files):
    """读出这些文件在**索引**里的 blob 内容。

    实现说明（三个踩过的坑）：
      1. `git cat-file --batch` 收裸路径会回 "missing" —— 它只认 object name。
         所以先用 `git ls-files -s` 拿到 blob OID，再喂给 --batch。
      2. 走管道统计字节会被 PowerShell 的文本管道改写（LF→CRLF 之类），
         必须用 capture_output 拿原始字节，否则数字全错。
      3. 2026-12-23：`ls-files -s` 同样要加 `-z`，否则中文路径被引号包住，
         `path in want` 匹配不上 → 该文件的 blob 读不到 → 静默漏检（同上）。
    """
    if not files:
        return {}
    ls = subprocess.run(['git', '-C', ROOT, 'ls-files', '-s', '-z'],
                        capture_output=True).stdout
    oid_of = {}
    want = set(files)
    for raw in ls.split(b'\x00'):
        if not raw:
            continue
        entry = raw.decode('utf-8', errors='replace')
        meta, _, path = entry.partition('\t')
        parts = meta.split()
        if len(parts) >= 3 and path in want:
            oid_of[path] = parts[1]
    if not oid_of:
        return {}

    proc = subprocess.Popen(
        ['git', '-C', ROOT, 'cat-file', '--batch'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    payload = ('\n'.join(oid_of.values()) + '\n').encode('utf-8')
    out, _ = proc.communicate(payload)

    # 输出格式: "<oid> <type> <size>\n<bytes>\n" 逐个拼接
    data_by_oid = {}
    pos = 0
    while True:
        nl = out.find(b'\n', pos)
        if nl < 0:
            break
        header = out[pos:nl].split()
        if len(header) < 3:
            break
        size = int(header[2])
        start = nl + 1
        data_by_oid[header[0].decode()] = out[start:start + size]
        pos = start + size + 1          # 跳过数据后的换行

    return {path: data_by_oid.get(oid, b'') for path, oid in oid_of.items()}


def main():
    ap = argparse.ArgumentParser(description='行尾卫生守门（blob 无 CR / 工作区无双 CR）')
    ap.add_argument('--quiet', '-q', action='store_true', help='不输出统计信息')
    args = ap.parse_args()

    files = tracked_text_files()
    blobs = read_blobs(files)

    blob_bad = []       # blob 里有 CR
    worktree_bad = []   # 工作区有双 CR
    for f in files:
        data = blobs.get(f)
        if data is not None and b'\r' in data:
            blob_bad.append((f, data.count(b'\r\n'), data.count(b'\r\r\n')))
        path = os.path.join(ROOT, f.replace('/', os.sep))
        if not os.path.isfile(path):
            continue
        try:
            with open(path, 'rb') as fh:
                raw = fh.read()
        except OSError:
            continue
        if b'\r\r\n' in raw:
            worktree_bad.append((f, raw.count(b'\r\r\n')))

    if not args.quiet:
        print('检查文本文件: %d' % len(files))

    if blob_bad:
        print('\n❌ blob 里出现 CR（%d 个文件）—— 仓库策略是 blob 一律 LF：' % len(blob_bad))
        for f, c, cc in blob_bad[:30]:
            print('  %-52s CRLF=%-5d 双CR=%d' % (f, c, cc))
        print('\n修法：对每个文件执行「归一为 LF」后重新提交；'
              '或用 git add --renormalize . 一次性重写。')

    if worktree_bad:
        print('\n❌ 工作区出现双 CR（\\r\\r\\n）（%d 个文件）—— '
              '通常是脚本把已有 CRLF 的内容又 replace("\\n","\\r\\n") 了一遍：' % len(worktree_bad))
        for f, c in worktree_bad[:30]:
            print('  %-52s 双CR=%d' % (f, c))

    if not blob_bad and not worktree_bad:
        if not args.quiet:
            print('✅ blob 全 LF，工作区无双 CR')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
