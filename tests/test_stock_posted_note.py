"""stock_posted_note 前端检查 —— jsdom 跑三页备注弹框「过账时只发 order_note」。

沿用 tests/test_placement_match_toggle.py 的包装模式:独立 node 脚本 + pytest 跑它。
node 不存在时 skip（不阻断主测试套件）。
"""
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class JsdomStockPostedNoteTests(unittest.TestCase):

    @unittest.skipUnless(
        Path('tests', 'stock_posted_note_check.js').exists()
        and shutil.which('node') is not None,
        '需要 node + tests/stock_posted_note_check.js 才能跑',
    )
    def test_stock_posted_note_jsdom(self):
        proc = subprocess.run(
            ['node', 'tests/stock_posted_note_check.js'],
            capture_output=True,
        )
        if proc.returncode != 0:
            self.fail(
                f"stock_posted_note_check.js 退出码 {proc.returncode}\n"
                f"STDOUT: {proc.stdout.decode('utf-8', errors='replace')}\n"
                f"STDERR: {proc.stderr.decode('utf-8', errors='replace')}"
            )
        out = proc.stdout.decode('utf-8', errors='replace')
        self.assertIn('✅ stock_posted_note_check 通过', out,
                      f'jsdom 检查脚本未通过:\n{out}')


if __name__ == '__main__':
    unittest.main()
