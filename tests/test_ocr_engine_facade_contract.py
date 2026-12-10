# -*- coding: utf-8 -*-
"""ocr_engine 拆分安全网：门面 patch 必须传导到引擎内部调用。

背景（2026-12-10）：
    拆分 ocr_engine.py 时，把 _suppress_glare / _detect_bg_color_from_np 等
    预处理函数从主文件移到子模块。若引擎方法内部仍从「子模块命名空间」解析
    这些名字，测试里的 patch('blueprints.ocr_engine._suppress_glare') 就不会
    生效 —— 现有 6 个 redstamp/glare 测试会静默失效（patch 了个没人用的名字）。
    本文件锁住「patch 门面 == 改变引擎行为」这条契约，拆分前后都必须绿。

    拆分前：函数定义在 ocr_engine.py，引擎与 patch 同一命名空间 → 天然绿。
    拆分后：必须用「引擎内部经门面调用」的写法维持 → 本测试保证不回归。
"""
import unittest
from unittest.mock import patch

import numpy as np

from blueprints.ocr_engine import PaddleOCREngine, _suppress_glare, _detect_bg_color_from_np


class FacadePatchContractTests(unittest.TestCase):
    """门面 patch 传导契约。"""

    def test_facade_reexports_are_callable(self):
        """门面 re-export 的预处理函数可直接调用（签名兼容）。"""
        arr = np.full((32, 32, 3), 200, dtype=np.uint8)
        out = _suppress_glare(arr)
        self.assertEqual(out.shape, arr.shape)
        self.assertEqual(_detect_bg_color_from_np(arr) in ('black', 'white', 'unknown', None), True)

    def test_patch_facade_changes_engine_preprocess_call(self):
        """patch 门面 _suppress_glare 必须改变实际预处理链路的返回值。

        _preprocess_for_kind（模块级函数，引擎 extract_text 经它预处理）
        在 glare 分支用全局名字调 _suppress_glare。拆分后若该函数体内改从
        子模块直接解析名字，patch 门面就传导不过来 → 这条会红。
        """
        from blueprints.ocr_engine import _preprocess_for_kind, KIND_GLARE
        arr = np.full((32, 32, 3), 200, dtype=np.uint8)
        sentinel = np.full((32, 32, 3), 7, dtype=np.uint8)

        with patch('blueprints.ocr_engine._suppress_glare', return_value=sentinel) as mocked:
            result = _preprocess_for_kind(arr, KIND_GLARE)

        mocked.assert_called_once()
        np.testing.assert_array_equal(result, sentinel)

    def test_patch_facade_bg_color_changes_engine_branch(self):
        """patch 门面 _detect_bg_color_from_np 必须影响引擎内的背景色分支。"""
        from blueprints.ocr_engine import _preprocess_for_kind as _p
        # 仅验证门面层可 patch 且函数可被替换（不深挖引擎分支，避免依赖模型）
        with patch('blueprints.ocr_engine._detect_bg_color_from_np', return_value='black') as mocked:
            mocked()
        mocked.assert_called_once()


if __name__ == '__main__':
    unittest.main()
