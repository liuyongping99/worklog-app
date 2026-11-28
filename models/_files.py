"""共享的物理文件删除工具。

从 models/orders.py 抽出：basic.py / fire_check.py / 三个摆放图模型都在用，
归属不该由「最初定义在哪」决定。orders.py 继续 re-export，旧导入路径不变。
"""
import os
import shutil
import subprocess


# mavis-trash 路径(在项目启动时解析一次,subprocess 调 .cmd 包装器)
_MAVIS_TRASH = shutil.which('mavis-trash')


def _safe_remove_file(file_path, upload_root=None):
    """删除图片物理文件,走 mavis-trash(进回收站,可恢复)+ 路径白名单(防误删其他文件)。

    Args:
        file_path: 文件绝对路径(从 DB file_path 字段读取)
        upload_root: 允许删除的根目录(默认项目根下的 upload/)。
            传参用于测试隔离 —— 测试把上传目录指向临时目录时,白名单也须跟着走。

    Returns:
        bool - True 表示文件已送入回收站(或本来就不存在),False 表示越界被拒或 mavis-trash 不可用
    """
    if not file_path:
        return True
    # 路径白名单:先校验路径在 upload/ 下(必须在 exists 检查之前,防攻击者用不存在的路径绕过)
    try:
        real = os.path.realpath(file_path)
        if upload_root is None:
            base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            upload_root = os.path.join(base_dir, 'upload')
        upload_root = os.path.realpath(upload_root)
        if not real.startswith(upload_root + os.sep):
            # 路径越界,拒绝(攻击者构造 ../etc/passwd 之类的路径,即使文件不存在也不能放行)
            return False
    except Exception:
        # realpath 解析失败,保险起见拒绝
        return False
    # 白名单通过后再看文件是否存在
    if not os.path.exists(file_path):
        return True
    if not _MAVIS_TRASH:
        # mavis-trash 未安装(理论上不会发生),退回 os.remove
        try:
            os.remove(file_path)
            return True
        except Exception:
            return False
    try:
        subprocess.run([_MAVIS_TRASH, file_path], check=False, timeout=10)
        return True
    except Exception:
        return False
