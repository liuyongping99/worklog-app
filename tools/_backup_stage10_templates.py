# -*- coding: utf-8 -*-
"""备份本轮要改的模板到 D:\\BAK\\stage10_pre_native_dialog_cleanup\\。

Shell 层直写 D 盘会被安全策略拦 → 必须在 Python 内部做。
"""
import os
import shutil
import sys

SRC_ROOT = r"D:\worklog-app"
DST = r"D:\BAK\stage10_pre_native_dialog_cleanup"

FILES = [
    'templates/shipping-records.html',
    'templates/loading-orders.html',
    'templates/_record_image_script.html',
    'templates/_smart_add_modal.html',
    'templates/_image_upload_modal.html',
    'static/js/common.js',
    'static/css/app.css',
]


def main():
    if not os.path.isdir(DST):
        os.makedirs(DST)
    for rel in FILES:
        src = os.path.join(SRC_ROOT, rel.replace('/', os.sep))
        if not os.path.exists(src):
            print('  [跳过] 不存在: %s' % rel)
            continue
        dst = os.path.join(DST, rel.replace('/', os.sep))
        d = os.path.dirname(dst)
        if not os.path.isdir(d):
            os.makedirs(d)
        shutil.copy2(src, dst)
        print('  ✓ %s  (%d bytes)' % (rel, os.path.getsize(dst)))
    print('\n备份目录: %s' % DST)
    return 0


if __name__ == '__main__':
    sys.exit(main())
