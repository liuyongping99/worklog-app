"""stock_posted_refresh —— 钉住 refreshStockBadges() 会回写 group 的 data-posted。

沿用 tests/test_stock_posted_note.py 的包装模式:独立 node 脚本 + pytest 跑它。
node 或 jsdom 不可用时 skip(不阻断主测试套件)。

⚠️ 2026-12-07 评审:上一轮被指出「守卫不红」的洞 —— 这次必须有测试钉住
「过账后 data-posted 变 '1'、冲销后变 '0'、且判据用的是 has_live_posting 而不是 can_reverse」。
真正的断言在 tests/stock_posted_refresh_check.js(抠线上模板里的函数体在 jsdom 里跑),
这里只负责跑它并把失败原样抛出来。
"""
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPO_ROOT = Path(__file__).resolve().parent.parent
CHECK_JS = REPO_ROOT / 'tests' / 'stock_posted_refresh_check.js'


def _has_node_and_jsdom():
    """node 存在 **且** 能 require('jsdom')。

    ⚠️ 只查 `shutil.which('node')` 不够:换台没装 node_modules 的机器,
    node 会在 `require('jsdom')` 处抛 → 退出码 1 → 测试**失败**(而不是 docstring 承诺的 skip)。
    """
    node = shutil.which('node')
    if not node:
        return False
    try:
        probe = subprocess.run(
            [node, '-e', "require('jsdom')"],
            capture_output=True,
            cwd=str(REPO_ROOT),
        )
    except OSError:
        return False
    return probe.returncode == 0


class JsdomStockPostedRefreshTests(unittest.TestCase):

    @unittest.skipUnless(
        CHECK_JS.exists() and _has_node_and_jsdom(),
        '需要 node + jsdom + tests/stock_posted_refresh_check.js 才能跑',
    )
    def test_stock_posted_refresh_jsdom(self):
        proc = subprocess.run(
            ['node', str(CHECK_JS)],
            capture_output=True,
            cwd=str(REPO_ROOT),
        )
        if proc.returncode != 0:
            self.fail(
                f"stock_posted_refresh_check.js 退出码 {proc.returncode}\n"
                f"STDOUT: {proc.stdout.decode('utf-8', errors='replace')}\n"
                f"STDERR: {proc.stderr.decode('utf-8', errors='replace')}"
            )
        out = proc.stdout.decode('utf-8', errors='replace')
        self.assertIn('✅ stock_posted_refresh_check 通过', out,
                      f'jsdom 检查脚本未通过:\n{out}')


if __name__ == '__main__':
    unittest.main()
