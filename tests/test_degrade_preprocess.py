"""退化类型预处理层健壮性单测(2026-12-06 重写)。

⚠️ 本文件原名 `test_clahe_preprocessing.py`,测的是 `PaddleOCREngine._enhance_wrinkle_label`
   (numpy 手写 CLAHE)。2026-08-28 commit afd5e2a 实测「CLAHE/降阈值对无表格线几乎无效,
   正确解法是重建行结构」,把 CLAHE 整条路径删了,换成**退化类型分桶**:

       form_nolines → 分行 OCR(不做图级预处理)
       glare        → _suppress_glare(MSRCR 简化版去反光)
       redstamp     → _suppress_red_stamp(HSV 擦红章)
       None         → 默认 _ocr,不做任何预处理

   → CLAHE 的 7 条断言全部指向已删除的符号,属于**过期断言**(2026-12-06 判定)。

本文件保留原 CLAHE 版的**健壮性意图**(形状不变 / 异常不外泄 / 空输入不崩),
但被测对象换成当前真实存在的预处理函数。这层契约此前没有直接单测:
  - _suppress_glare 的**函数自身**行为:只有 test_form_nolines_glare_fallback.py
    覆盖了「调用次数」与「调用抛异常时主流程不挂」,没覆盖函数自身的 shape/异常契约。
  - _preprocess_for_kind 的**路由**也没有直接单测。
  (红章侧的像素级不变量由 tests/test_ocr_extract_text.py::RedStampSuppressionTests 覆盖。)
"""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blueprints.ocr_engine import (  # noqa: E402
    KIND_FORM_NOLINES, KIND_GLARE, KIND_REDSTAMP,
    _preprocess_for_kind, _suppress_glare,
)


def _make_uneven_image(size: int = 64) -> np.ndarray:
    """合成图:白底 + 黑块 + 正弦波亮度变化(模拟塑膜反光)。"""
    img = np.full((size, size, 3), 240, dtype=np.uint8)
    img[10:30, 10:30] = 0
    yy, xx = np.mgrid[:size, :size]
    wave = (np.sin(xx / size * np.pi * 4) * 0.5 + 1.0)
    img = np.clip(img.astype(np.float32) * wave[..., None], 0, 255).astype(np.uint8)
    return img


class PreprocessForKindRoutingTests(unittest.TestCase):
    """_preprocess_for_kind 的路由契约。"""

    def test_none_kind_returns_same_object(self):
        """kind=None → 原样返回同一对象(不复制、不预处理)。"""
        img = _make_uneven_image()
        out = _preprocess_for_kind(img, None)
        self.assertIs(out, img, 'kind=None 必须原样返回,不能产生新数组')

    def test_form_nolines_is_not_image_level_preprocess(self):
        """form_nolines 走分行 OCR,不做图级预处理 → 原样返回。"""
        img = _make_uneven_image()
        out = _preprocess_for_kind(img, KIND_FORM_NOLINES)
        self.assertIs(out, img,
            'form_nolines 不是图级退化,不应被 _preprocess_for_kind 改写')

    def test_glare_routes_to_suppress_glare(self):
        """kind=glare → 调 _suppress_glare。"""
        img = _make_uneven_image()
        out = _preprocess_for_kind(img, KIND_GLARE)
        self.assertIsNot(out, img, 'glare 应返回 _suppress_glare 的结果')
        self.assertEqual(out.shape, img.shape, 'glare 预处理必须保持形状')
        self.assertEqual(out.dtype, np.uint8, 'glare 预处理必须保持 dtype')

    def test_redstamp_routes_to_suppress_red_stamp(self):
        """kind=redstamp → 调 _suppress_red_stamp(而不是 glare)。"""
        img = np.full((10, 10, 3), 255, dtype=np.uint8)
        img[3:7, 3:7] = (200, 60, 60)   # 亮红章
        out = _preprocess_for_kind(img, KIND_REDSTAMP)
        self.assertTrue((out[3:7, 3:7] == 255).all(),
                        'redstamp 应擦掉亮红章像素,而不是走 glare')


class SuppressGlareRobustnessTests(unittest.TestCase):
    """_suppress_glare 的健壮性契约(原 CLAHE 版同款意图)。"""

    def test_preserves_shape_and_dtype(self):
        """输出必须与输入同 shape、同 dtype(uint8)。"""
        img = _make_uneven_image()
        out = _suppress_glare(img)
        self.assertEqual(out.shape, img.shape)
        self.assertEqual(out.dtype, np.uint8)

    def test_handles_gracefully_on_empty_array(self):
        """空数组不得抛异常(内部兜底返回原图)。"""
        empty = np.zeros((0, 0, 3), dtype=np.uint8)
        out = _suppress_glare(empty)
        self.assertEqual(out.shape, empty.shape)

    def test_handles_invalid_shape(self):
        """非法形状(1 维 / 2 维灰度)不得抛异常。"""
        for bad in (np.zeros(10, dtype=np.uint8), np.zeros((8, 8), dtype=np.uint8)):
            with self.subTest(shape=bad.shape):
                out = _suppress_glare(bad)
                self.assertEqual(out.shape, bad.shape)

    def test_exception_returns_original_image(self):
        """内部异常必须被吞掉并返回原图(设计硬约束:预处理不抛)。"""
        img = _make_uneven_image()
        broken = np.array([1, 2, 3], dtype=np.uint8)   # 会在 lum 计算里炸
        out = _suppress_glare(broken)
        self.assertIs(out, broken, '异常路径必须原样返回入参')

    def test_label_contrast_preserved(self):
        """真实标签(白底黑字 + 塑膜波纹)的黑白对比必须保持。

        原 CLAHE 版有一条 `test_clahe_does_not_destroy_flat_image`(纯色图不被破坏)。
        换成 MSRCR 版后**纯色图不再保持不变** —— MSRCR 的 log 归一化会把
        零方差区域放大成强噪点(实测 σ=1 的近均匀噪声 → σ≈50)。
        但真实无纺布标签一定有文字(高对比),实测黑字块 10 → 10、背景 254 → 224,
        对比度保持 —— 这才是本层真正要保的契约。
        """
        img = np.full((64, 64, 3), 240, dtype=np.uint8)
        yy, xx = np.mgrid[:64, :64]
        wave = (np.sin(xx / 64 * np.pi * 4) * 0.5 + 1.0)
        img = np.clip(img.astype(np.float32) * wave[..., None], 0, 255).astype(np.uint8)
        img[12:40, 8:50] = 10        # 黑字块
        out = _suppress_glare(img)
        ink = out[12:40, 8:50].mean()
        paper = out[0:6, 0:6].mean()
        self.assertLess(ink, 60, f'黑字区应变暗,实测 mean={ink:.1f}')
        self.assertGreater(paper, 150, f'背景区应变亮,实测 mean={paper:.1f}')
        self.assertGreater(paper - ink, 100,
                           f'黑白对比必须保持,实测差值 {paper - ink:.1f}')


if __name__ == '__main__':
    unittest.main()
