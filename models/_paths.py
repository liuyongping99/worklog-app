# -*- coding: utf-8 -*-
"""图片路径的单一权威定义。

背景
----
项目里「仓库根目录 / 上传根目录 / 路径→URL 转换」散落在 11 个模块各自推导
（`os.path.dirname(os.path.dirname(os.path.abspath(__file__)))` 出现 6 次，
`os.path.join(..., 'upload')` 出现 4 次），路径→URL 的解析又各写一份
（`get_relative_path` 在 orders.py 3 处 + point_count.py 1 处）。
改动一处忘了另一处 → 行为漂移。

口径（**与 CLAUDE.md §9 一致，不要改成相对路径**）
------------------------------------------------
DB 的 `*_images.file_path` 列存**绝对 Windows 路径**，例如
`D:\\WORKLOG-APP\\upload\\2026-05\\abc.png`。换盘符时用
`tools/migrate_paths.py` 批量改写，用 `tools/verify_paths_after_move.py` 校验。

三层分工：
- **DB**    绝对路径（D:\\...\\upload\\2026-05\\abc.png）
- **磁盘**  同上（DB 里的值可直接 open / os.remove）
- **URL**   /upload/2026-05/abc.png（由 `to_relative_path()` 从绝对路径切出）

渲染层只认 URL（`img.relative_path`），文件系统层只认绝对路径。
`to_relative_path()` 是两者之间唯一的转换点。

为什么放在 models/ 而不是 blueprints/_helpers.py
----------------------------------------------
models/ 与 blueprints/ 都要用；models/ 不能 import blueprints/（循环依赖），
而 blueprints/ 可以 import models/。故权威实现放 models/，两处都从它取。
"""
import os


# ── 仓库根目录与上传根目录（全项目唯一定义）────────────────────────
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 上传根目录：用户上传的图片都在这下面，按 YYYY-MM 分月。
# 注意：realpath 归一化，用于文件删除白名单比对（防 ../ 越界）。
UPLOAD_ROOT = os.path.realpath(os.path.join(BASE_DIR, 'upload'))


def to_relative_path(file_path):
    """把 DB 里的绝对路径转成「相对 upload/ 的正斜杠路径」，供拼 URL 用。

    兼容历史数据里混用的几种格式：
      - 绝对路径 + 反斜杠： D:\\...\\upload\\2026-05\\a.png
      - 绝对路径 + 正斜杠： D:/.../upload/2026-05/a.png
      - 已是相对路径：       2026-05/a.png
    返回值统一用正斜杠（URL 友好）。空值返回空串。
    """
    if not file_path:
        return ''
    path = str(file_path).replace('\\', '/')
    # 去掉 "upload/" 之前的所有前缀（含绝对路径）
    if 'upload/' in path:
        path = path.split('upload/', 1)[1]
    return path.lstrip('/')


def to_absolute_path(file_path):
    """把相对路径（或历史绝对路径）解析成磁盘绝对路径。

    注意：DB 存的是绝对路径，这个函数主要用于「只拿到相对路径」的场景，
    以及测试里临时拼路径。与 to_relative_path 互为逆运算。
    """
    rel = to_relative_path(file_path)
    if not rel:
        return ''
    return os.path.join(BASE_DIR, 'upload', *rel.split('/'))


__all__ = ['BASE_DIR', 'UPLOAD_ROOT', 'to_relative_path', 'to_absolute_path']
