"""PaddleOCREngine 退化类型路由单测(2026-12-06 重写路由部分)。

⚠️ 本文件原测的是 `apply_wrinkle_enhance=True` 时的 **CLAHE 增强**路径
   (`_enhance_wrinkle_label`)。2026-08-28 commit afd5e2a 删掉了 CLAHE 整条路径,
   改成**退化类型分桶**:
       form_nolines → 分行 OCR(不做图级预处理)
       glare        → _suppress_glare(MSRCR 去反光)
       redstamp     → _suppress_red_stamp(HSV 擦红章)
       None         → 默认 _ocr
   `apply_wrinkle_enhance` 降级为**向后兼容别名**,由 `_resolve_kind` 映射到
   KIND_FORM_NOLINES —— 语义没变,只是换了实现。

因此原来 6 条断言里有 5 条指向已删除的符号(`_enhance_wrinkle_label`),
属于**过期断言**;重写后断言的是当前真实契约:
   - `_resolve_kind` 的别名映射(纯函数,无 IO)
   - kind → OCR 引擎 / OCR 路径的路由
   - 默认路径向后兼容(老调用方零感知)

保留不动的两条(与 CLAHE 无关,一直通过):
   - __init__ 默认 _wrinkle_ocr = None
   - _ensure_model 单飞失败回退 _ocr

全局约束:
- apply_wrinkle_enhance=False 为默认值,老调用方零感知
- _wrinkle_ocr 加载失败时路由回 _ocr(在 _ensure_model 内部 try/except 处理)
"""
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from blueprints.ocr_engine import (
    KIND_FORM_NOLINES, PaddleOCREngine,
)


def _make_fake_paddleocr_module():
    """Create a fake `paddleocr` module object WITHOUT inserting it into sys.modules.

    Usage with auto-cleanup:
        with patch.dict(sys.modules, {'paddleocr': fake}):
            # ... use fake ...
        # sys.modules is restored on exit (no leak to other tests)

    `patch.dict` is preferred over direct `sys.modules['paddleocr'] = ...` because
    it auto-restores the original state on context exit (no leak to other tests).
    """
    fake_paddleocr = types.ModuleType('paddleocr')
    fake_paddleocr.PaddleOCR = MagicMock(name='PaddleOCR_class')
    return fake_paddleocr, fake_paddleocr.PaddleOCR


def _fake_rgb(size: int = 16) -> np.ndarray:
    """造一张假的 RGB 数组(_resize_if_needed 正常返回的就是这种)。"""
    return np.full((size, size, 3), 240, dtype=np.uint8)


class PaddleOCRWrinkleParamTests(unittest.TestCase):
    """PaddleOCREngine 退化类型路由。"""

    def _make_engine(self):
        """构造 PaddleOCREngine 实例,塞入两个 MagicMock 替代真实 _ocr / _wrinkle_ocr。"""
        engine = PaddleOCREngine.__new__(PaddleOCREngine)
        engine._ocr = MagicMock(name='_ocr')
        engine._wrinkle_ocr = MagicMock(name='_wrinkle_ocr')
        return engine

    # ── 一直通过的两条(与 CLAHE 无关)────────────────────────────────

    def test_init_sets_wrinkle_ocr_to_none(self):
        """__init__ 必须设 _wrinkle_ocr = None。

        使用真正的 __init__(不绕过 __new__),防止以后误改默认值悄悄失效。
        """
        engine = PaddleOCREngine()
        self.assertIsNone(engine._wrinkle_ocr,
            'PaddleOCREngine.__init__ 必须把 _wrinkle_ocr 初始化为 None,'
            '否则 extract_text 的 `or self._ocr` 兜底判断失效')
        self.assertIsNone(engine._ocr,
            '_ocr 也应该是 None(避免后续修改误动默认初始值)')

    def test_ensure_model_wrinkle_load_failure_falls_back_to_ocr(self):
        """_wrinkle_ocr 实例化失败时,仍能回退到 _ocr(而不是 NameError 被吞)。

        Patch 方式:用 `patch.dict(sys.modules, ...)` 把 fake 模块塞到 sys.modules,
        上下文退出时自动还原 —— 不会泄露给其他测试。fake 模块让
        `from paddleocr import PaddleOCR` 走 fake,不触发真 paddleocr import chain
        (该 chain 会拉 torch DLL,在某些 Windows worktree 触发 0xc0000139)。
        """
        fake_paddleocr, mock_paddle_cls = _make_fake_paddleocr_module()
        engine = PaddleOCREngine()  # _ocr = None, _wrinkle_ocr = None
        fake_ocr_instance = MagicMock(name='_ocr_instance')
        # 第一次调用(_ocr 分支进入)— 返回正常实例
        # 第二次调用(_wrinkle_ocr 分支)— 抛异常,触发 except 回退
        mock_paddle_cls.side_effect = [fake_ocr_instance, RuntimeError('模拟加载失败')]
        with patch.dict(sys.modules, {'paddleocr': fake_paddleocr}):
            engine._ensure_model()
        self.assertIs(engine._wrinkle_ocr, engine._ocr,
            'PaddleOCR 第二次实例化失败时,'
            'engine._wrinkle_ocr 必须回退到 engine._ocr;'
            f'实际 _wrinkle_ocr={engine._wrinkle_ocr!r} _ocr={engine._ocr!r}')
        self.assertIs(engine._ocr, fake_ocr_instance,
            '_ocr 应是第一次 PaddleOCR() 的返回值(因为已经走了 _wrinkle_ocr 回退分支)')

    # ── 路由(2026-12-06 重写)────────────────────────────────────────

    def test_resolve_kind_maps_deprecated_alias_to_form_nolines(self):
        """apply_wrinkle_enhance=True 必须映射到 KIND_FORM_NOLINES(向后兼容别名)。

        这是 CLAHE 时代的 apply_wrinkle_enhance 参数在新架构下的等价语义:
        True ≈ 无表格线表单 → 分行 OCR。
        """
        engine = self._make_engine()
        self.assertEqual(
            engine._resolve_kind(None, True), KIND_FORM_NOLINES,
            'apply_wrinkle_enhance=True 的兼容别名必须映射到 KIND_FORM_NOLINES')
        self.assertIsNone(engine._resolve_kind(None, False),
                          'apply_wrinkle_enhance=False → kind=None(默认路径)')
        self.assertIsNone(engine._resolve_kind(None, False) or None,
                          '默认路径必须返回 None')
        # 显式 kind 优先于兼容别名
        self.assertEqual(engine._resolve_kind('glare', True), 'glare',
                          '显式 preprocess_kind 必须优先于兼容别名')

    def test_extract_text_accepts_default_param(self):
        """无参调用不抛 TypeError —— 默认值向后兼容。"""
        engine = self._make_engine()
        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=_fake_rgb()):
            engine._ocr.ocr.return_value = [[[[0, 0], ['hello', 0.99]]]]
            result = engine.extract_text(b'fake_image_bytes')
        self.assertEqual(result, 'hello',
            '无参调用应走默认路径, 正常返回 OCR 文本')
        engine._ocr.ocr.assert_called_once()

    def test_extract_text_routes_to_normal_ocr_when_no_kind(self):
        """kind=None → _ocr.ocr 被调,_wrinkle_ocr.ocr 不被调。"""
        engine = self._make_engine()
        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=_fake_rgb()):
            engine._ocr.ocr.return_value = [[[[0, 0], ['normal', 0.95]]]]
            result = engine.extract_text(b'fake', apply_wrinkle_enhance=False)
        self.assertEqual(result, 'normal')
        engine._ocr.ocr.assert_called_once()
        engine._wrinkle_ocr.ocr.assert_not_called()

    def test_extract_text_routes_to_form_lines_when_true(self):
        """apply_wrinkle_enhance=True → 走 _extract_form_lines 分行 OCR。

        注意:不再断言 `_wrinkle_ocr.ocr` 被调 —— 分行 OCR 内部按行调用 OCR,
        与旧版「整个图片交给 _wrinkle_ocr.ocr」不是同一形态。
        """
        engine = self._make_engine()
        img = _fake_rgb()
        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=img), \
             patch.object(engine, '_extract_form_lines',
                          return_value=(['wrinkle'], [0.95])) as mock_lines, \
             patch('blueprints.ocr_engine._detect_bg_color_from_np',
                   return_value='black'), \
             patch('blueprints.ocr_engine._suppress_glare', side_effect=lambda *a, **kw: img):
            result = engine.extract_text(b'fake', apply_wrinkle_enhance=True)
        self.assertEqual(result, 'wrinkle',
            'apply_wrinkle_enhance=True 时应返回分行 OCR 的结果')
        mock_lines.assert_called_once()
        # 默认路径的整图 OCR 不该被调
        engine._ocr.ocr.assert_not_called()

    def test_extract_text_with_conf_routes_correctly(self):
        """extract_text_with_conf 同样支持退化类型路由。"""
        engine = self._make_engine()
        # 默认路径
        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=_fake_rgb()):
            engine._ocr.ocr.return_value = [[[[0, 0], ['normal', 0.92]]]]
            text, conf = engine.extract_text_with_conf(b'fake', apply_wrinkle_enhance=False)
        self.assertEqual(text, 'normal')
        self.assertAlmostEqual(conf, 0.92)
        engine._ocr.ocr.assert_called_once()
        engine._wrinkle_ocr.ocr.assert_not_called()

        # form_nolines 路径
        engine._ocr.reset_mock()
        img = _fake_rgb()
        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=img), \
             patch.object(engine, '_extract_form_lines',
                          return_value=(['wrinkle'], [0.88])), \
             patch('blueprints.ocr_engine._detect_bg_color_from_np',
                   return_value='black'), \
             patch('blueprints.ocr_engine._suppress_glare', side_effect=lambda *a, **kw: img):
            text, conf = engine.extract_text_with_conf(b'fake', apply_wrinkle_enhance=True)
        self.assertEqual(text, 'wrinkle')
        self.assertAlmostEqual(conf, 0.88)
        engine._ocr.ocr.assert_not_called()

    def test_extract_text_without_enhance_skips_form_lines(self):
        """apply_wrinkle_enhance=False / 默认 → 不走分行 OCR。"""
        engine = self._make_engine()
        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=_fake_rgb()), \
             patch.object(engine, '_extract_form_lines') as mock_lines:
            engine._ocr.ocr.return_value = [[[[0, 0], ['x', 0.99]]]]
            engine.extract_text(b'fake', apply_wrinkle_enhance=False)
            engine.extract_text(b'fake')
        mock_lines.assert_not_called()


if __name__ == '__main__':
    unittest.main()
