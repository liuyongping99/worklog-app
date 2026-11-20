"""一次性补备：把 D:\\WORKLOG-APP\\upload\\<YYYY-MM>\\ 下所有历史图片同步到 E:\\BAK\\upload\\<YYYY-MM>\\。

- 只扫 YYYY-MM 格式目录（跳过 voice-debug 等）
- 只扫图片扩展名 (.jpg/.jpeg/.png/.gif/.webp/.bmp)
- 复用 backup_to_ebak（幂等：已存在跳过，失败仅 warning 不中断）
- 统计：扫描数 / 新备 / 跳过 / 失败 / 字节
"""
import os, re, sys, time
sys.path.insert(0, r'D:\WORKLOG-APP')
from blueprints._helpers import backup_to_ebak, EBAK_UPLOAD_ROOT, BASE_DIR

UPLOAD_ROOT = os.path.join(BASE_DIR, 'upload')
MONTH_RE = re.compile(r'^\d{4}-\d{2}$')
IMG_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp'}

scanned = 0; new_bak = 0; skipped = 0; failed = 0
total_bytes = 0; bak_bytes = 0
month_dirs = []
t0 = time.time()

for entry in sorted(os.listdir(UPLOAD_ROOT)):
    full = os.path.join(UPLOAD_ROOT, entry)
    if not os.path.isdir(full):
        continue
    if not MONTH_RE.match(entry):
        print(f'[skip] 非月份目录: {entry}')
        continue
    month_dirs.append(entry)
    m_scanned = m_new = m_skip = 0
    for fname in os.listdir(full):
        fpath = os.path.join(full, fname)
        if not os.path.isfile(fpath):
            continue
        ext = os.path.splitext(fname)[1].lower()
        if ext not in IMG_EXTS:
            continue
        scanned += 1; m_scanned += 1
        fsize = os.path.getsize(fpath)
        total_bytes += fsize
        bak_path = os.path.join(EBAK_UPLOAD_ROOT, entry, fname)
        if os.path.exists(bak_path):
            skipped += 1; m_skip += 1
            continue
        backup_to_ebak(fpath)
        if os.path.exists(bak_path):
            new_bak += 1; m_new += 1
            bak_bytes += fsize
        else:
            failed += 1
    print(f'[done] {entry}: 扫描 {m_scanned} 新备 {m_new} 跳过 {m_skip}')

elapsed = time.time() - t0
print(f'\n=== 补备完成 (耗时 {elapsed:.1f}s) ===')
print(f'月份目录: {month_dirs}')
print(f'扫描图片: {scanned} 个 ({total_bytes/1e9:.2f} GB)')
print(f'新备份:   {new_bak} 个 ({bak_bytes/1e9:.2f} GB)')
print(f'已存在跳过: {skipped} 个')
print(f'失败:     {failed} 个')

# 验证：E:\BAK\upload 各月目录文件数 vs 原目录
print(f'\n=== 原/备对账 ===')
print(f'{"月份":<10}{"原目录":<10}{"备份目录":<10}{"一致":<6}')
for m in month_dirs:
    src = os.path.join(UPLOAD_ROOT, m)
    bak = os.path.join(EBAK_UPLOAD_ROOT, m)
    src_n = sum(1 for f in os.listdir(src) if os.path.isfile(os.path.join(src, f)) and os.path.splitext(f)[1].lower() in IMG_EXTS)
    bak_n = len(os.listdir(bak)) if os.path.isdir(bak) else 0
    print(f'{m:<10}{src_n:<10}{bak_n:<10}{"✓" if src_n == bak_n else "✗":<6}')
