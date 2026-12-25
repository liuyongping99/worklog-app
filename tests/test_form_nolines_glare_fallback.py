"""PaddleOCREngine form_nolines 路径 glare 抑制兜底单测。

背景(2026-09-02 订单 TD-2026-09-02-002 / 阿海):
明细 2502「黑磅布三文治 / 1.0中性 / 730y」行级图(image 3788,
file f888b1ab77744922bd483e28b7a8c44d.jpg)实际标注「厚度:1.0mm」,
PaddleOCR 走 form_nolines 路径时却漏第 2 行(厚度行),只识出品名/手感/底布 3 行,
AI 比对误判「厚度缺失」yellow。

实测:
  - 原图 form_nolines band OCR  → [品名, (空), 手感, 底布]         ← 漏厚度
  - glare 抑制后 form_nolines    → [(空), 厚度:1.0mm, 手感, 底布] ← 漏品名
  - 合并后                      → [品名, 厚度:1.0mm, 手感, 底布]    ← 完整

修复方向:extract_text / extract_text_with_conf 在 KIND_FORM_NOLINES 分支里
对原图 + glare 抑制图各跑一遍 _extract_form_lines,再按 _merge_form_candidates
逐行合并择优(空行让另一边的非空行补上)。

覆盖:
  - 原图漏字段(厚度)→ glare 图补回 (核心场景,本案)
  - glare 图漏字段(品名)→ 原图保留 (防御反向回归)
  - 非 form_nolines 路径不触发 glare 兜底 (避免性能回归)
"""
import unittest
from unittest.mock import MagicMock, patch

from blueprints.ocr_engine import PaddleOCREngine


class FormNolinesGlareFallbackTests(unittest.TestCase):
    """form_nolines 路径 glare 兜底 — 3 项核心覆盖。"""

    def _make_engine(self):
        engine = PaddleOCREngine.__new__(PaddleOCREngine)
        engine._ocr = MagicMock(name='_ocr')
        engine._wrinkle_ocr = MagicMock(name='_wrinkle_ocr')
        return engine

    # ── 核心场景 ─────────────────────────────────────────

    def test_orig_missing_thickness_glare_fills_it(self):
        """场景 1: 原图漏「厚度」(本案),glare 图应补回。

        _extract_form_lines 返回值约定: (lines: list[str], confs: list[float])
        - 第一次调(原图)→ [品名, (空), 手感, 底布]
        - 第二次调(glare) → [(空), 厚度, 手感, 底布]

        期望 extract_text 返回 ['品名', '厚度:1.0mm', '手感', '底布']。
        """
        engine = self._make_engine()
        np_orig = MagicMock(name='np_orig')
        np_glare = MagicMock(name='np_glare')

        # _extract_form_lines 是被调两次的关键函数 (原图 + glare)
        engine._extract_form_lines = MagicMock(side_effect=[
            (['品名:磅布三文治', '', '手感:中性', '底布:磅布'],
             [0.99, 0.88, 0.97, 0.77]),  # 原图:漏第 2 行(厚度)
            (['', '厚度:1.0mm', '手感:中性', '底布:磅布'],
             [0.99, 0.99, 0.99, 0.99]),  # glare:补回第 2 行,但丢第 1 行
        ])

        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=b'data'), \
             patch('blueprints.ocr_engine.Image.open'), \
             patch('blueprints.ocr_engine.np.array', return_value=np_orig), \
             patch('blueprints.ocr_engine._suppress_glare',
                   side_effect=lambda *a, **kw: np_glare), \
             patch('blueprints.ocr_engine._detect_bg_color_from_np',
                   return_value='black'):
            text = engine.extract_text(b'fake', preprocess_kind='form_nolines')

        lines = [l for l in text.split('\n') if l.strip()]
        joined = '|'.join(lines)

        # 厚度字段必须出现
        self.assertTrue(
            any('厚度' in l and '1.0' in l for l in lines),
            f'glare 兜底应补回「厚度:1.0mm」,实际结果:\n{text!r}')

        # 品名字段必须保留
        self.assertTrue(
            any('品名' in l and '磅布三文治' in l for l in lines),
            f'原图「品名:磅布三文治」应保留,实际结果:\n{text!r}')

        # 总行数=4 (空行被过滤)
        self.assertEqual(len(lines), 4,
            f'应输出 4 行非空字段,实际 {len(lines)} 行: {joined}')

    # ── 防御反向 ─────────────────────────────────────────

    def test_orig_complete_glare_worse_keeps_orig(self):
        """场景 2: 原图完整 → 窄触发跳过 glare,直接保留原图(零额外开销)。

        2026-12-16 起 glare 改为窄触发:4 行齐全 + 小数厚度 + 词典内品名
        视为完整,不再补跑 glare。
        """
        engine = self._make_engine()
        np_orig = MagicMock(name='np_orig')
        np_glare = MagicMock(name='np_glare')

        engine._extract_form_lines = MagicMock(side_effect=[
            (['品名:磅布三文治', '厚度:1.0mm', '手感:中性', '底布:磅布'],
             [0.99, 0.99, 0.99, 0.99]),
            (['品名:磅布三文治', '', '手感:中性', '底布:磅布'],
             [0.99, 0.88, 0.97, 0.77]),
        ])

        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=b'data'), \
             patch('blueprints.ocr_engine.Image.open'), \
             patch('blueprints.ocr_engine.np.array', return_value=np_orig), \
             patch('blueprints.ocr_engine._load_product_names',
                   return_value=['黑磅布三文治', '白磅布三文治']), \
             patch('blueprints.ocr_engine._suppress_glare',
                   side_effect=lambda *a, **kw: np_glare) as mock_glare, \
             patch('blueprints.ocr_engine._detect_bg_color_from_np',
                   return_value='black'):
            text = engine.extract_text(b'fake', preprocess_kind='form_nolines')

        self.assertEqual(mock_glare.call_count, 0,
            f'完整结果不应补跑 glare,实际 {mock_glare.call_count} 次')
        self.assertEqual(engine._extract_form_lines.call_count, 1,
            '完整结果只应跑一次主分行 OCR')
        self.assertIn('厚度', text,
            f'原图完整 → 应保留「厚度」,实际:\n{text!r}')
        self.assertIn('1.0', text,
            f'原图完整 → 应保留「1.0」,实际:\n{text!r}')

    # ── glare 异常路径不破坏主流程 ──────────────────────

    def test_glare_suppress_failure_falls_back_to_orig(self):
        """场景 3: _suppress_glare 抛异常时,主流程仍返回原图结果。"""
        engine = self._make_engine()
        np_orig = MagicMock(name='np_orig')

        # 原图残缺(缺厚度)才会进入 glare 兜底,从而真正覆盖异常分支
        engine._extract_form_lines = MagicMock(return_value=(
            ['品名:磅布三文治', '', '手感:中性', '底布:磅布'],
            [0.99, 0.99, 0.99, 0.99],
        ))

        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=b'data'), \
             patch('blueprints.ocr_engine.Image.open'), \
             patch('blueprints.ocr_engine.np.array', return_value=np_orig), \
             patch('blueprints.ocr_engine._suppress_glare',
                   side_effect=RuntimeError('glare fail')) as mock_glare, \
             patch('blueprints.ocr_engine._detect_bg_color_from_np',
                   return_value='black'):
            text = engine.extract_text(b'fake', preprocess_kind='form_nolines')

        self.assertEqual(mock_glare.call_count, 1, '残缺结果应尝试 glare 兜底一次')
        # 原图结果应保留 (不被 glare 异常吃掉)
        self.assertIn('品名', text)
        self.assertIn('底布', text)

    # ── 非 form_nolines 路径不触发 ────────────────────────

    def test_non_form_nolines_path_does_not_call_suppress_glare(self):
        """场景 4: 仅 form_nolines 路径触发 glare 兜底,其他路径不重复调。

        KIND_GLARE 本身就要调 _suppress_glare(那是它的设计目的),不在本测试范围。
        KIND_REDSTAMP 用 _suppress_red_stamp 不调 glare;None 路径不预处理。
        """
        engine = self._make_engine()
        for kind in (None, 'redstamp'):
            engine._ocr.ocr.reset_mock()
            engine._ocr.ocr.return_value = [[[[0, 0], ['hello', 0.95]]]]

            with patch.object(engine, '_ensure_model'), \
                 patch.object(engine, '_resize_if_needed', return_value=b'data'), \
                 patch('blueprints.ocr_engine.Image.open'), \
                 patch('blueprints.ocr_engine.np.array',
                       return_value=MagicMock(name='np_array')), \
                 patch('blueprints.ocr_engine._suppress_glare') as mock_glare, \
                 patch('blueprints.ocr_engine._suppress_red_stamp',
                       side_effect=lambda *a, **kw: MagicMock(name='np_red')):
                engine.extract_text(b'fake', preprocess_kind=kind)

            self.assertEqual(mock_glare.call_count, 0,
                f'preprocess_kind={kind!r} 不应调 _suppress_glare 兜底, '
                f'实际 {mock_glare.call_count} 次')

    def test_form_nolines_path_calls_suppress_glare_once(self):
        """场景 5: 残缺结果下 form_nolines 路径调 _suppress_glare 恰好 1 次(兜底)。

        确保兜底逻辑真实生效,而不是被 silent skip 掉;主结果缺厚度 → 触发。
        """
        engine = self._make_engine()
        np_orig = MagicMock(name='np_orig')
        np_glare = MagicMock(name='np_glare')

        engine._extract_form_lines = MagicMock(side_effect=[
            (['品名:磅布三文治', '', '手感:中性', '底布:磅布'],
             [0.99, 0.88, 0.97, 0.77]),
            (['', '厚度:1.0mm', '手感:中性', '底布:磅布'],
             [0.99, 0.99, 0.99, 0.99]),
        ])

        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=b'data'), \
             patch('blueprints.ocr_engine.Image.open'), \
             patch('blueprints.ocr_engine.np.array', return_value=np_orig), \
             patch('blueprints.ocr_engine._suppress_glare') as mock_glare, \
             patch('blueprints.ocr_engine._detect_bg_color_from_np',
                   return_value='black'):
            mock_glare.return_value = np_glare  # glare 返回新 numpy
            engine.extract_text(b'fake', preprocess_kind='form_nolines')

        # 兜底路径必须真的调用 _suppress_glare,且只调 1 次
        self.assertEqual(mock_glare.call_count, 1,
            f'form_nolines glare 兜底必须调 1 次,实际 {mock_glare.call_count} 次')

    # ── extract_text_with_conf 路径同构覆盖 ─────────────────

    def test_extract_text_with_conf_also_has_glare_fallback(self):
        """场景 6: extract_text_with_conf 也必须有 glare 兜底。

        背景:/re-ocr 端点(出货页 ↻重 OCR 按钮)走的是 extract_text_with_conf,
        而 extract_text 是整单路径。如果只修 extract_text,/re-ocr 按钮仍然漏字段
        (用户反馈 TD-2026-09-02-002 点重 OCR 后还是没厚度)。
        """
        engine = self._make_engine()
        np_orig = MagicMock(name='np_orig')
        np_glare = MagicMock(name='np_glare')

        engine._extract_form_lines = MagicMock(side_effect=[
            (['品名:磅布三文治', '', '手感:中性', '底布:磅布'],
             [0.99, 0.88, 0.97, 0.77]),  # 原图漏第 2 行
            (['', '厚度:1.0mm', '手感:中性', '底布:磅布'],
             [0.99, 0.99, 0.99, 0.99]),  # glare 补回
        ])

        with patch.object(engine, '_ensure_model'), \
             patch.object(engine, '_resize_if_needed', return_value=b'data'), \
             patch('blueprints.ocr_engine.Image.open'), \
             patch('blueprints.ocr_engine.np.array', return_value=np_orig), \
             patch('blueprints.ocr_engine._suppress_glare',
                   side_effect=lambda *a, **kw: np_glare), \
             patch('blueprints.ocr_engine._detect_bg_color_from_np',
                   return_value='black'):
            text, conf = engine.extract_text_with_conf(
                b'fake', preprocess_kind='form_nolines')

        # extract_text_with_conf 也必须能合并出厚度行
        self.assertIn('厚度', text,
            f'extract_text_with_conf glare 兜底也应补回「厚度」,实际:\n{text!r}')
        self.assertIn('1.0', text,
            f'extract_text_with_conf glare 兜底也应保留「1.0」,实际:\n{text!r}')

        # 平均置信度应被计算
        self.assertGreater(conf, 0.0)
        self.assertLessEqual(conf, 1.0)


class FormNolinesGlareTriggerTests(unittest.TestCase):
    """2026-12-16 窄触发判据 `_form_nolines_needs_glare` 单测。"""

    COMPLETE = ['品名：磅布三文治', '厚度：1.2mm', '手感：中性', '底布：磅布']

    def _needs(self, lines):
        with patch('blueprints.ocr_engine._PRODUCT_NAME_FREQ', []), \
             patch('blueprints.ocr_engine._load_product_names',
                   return_value=['黑磅布三文治', '白磅布三文治', '纯胶']):
            return PaddleOCREngine._form_nolines_needs_glare(lines)

    def test_complete_result_skips_glare(self):
        self.assertFalse(self._needs(self.COMPLETE))

    def test_color_prefix_product_still_known(self):
        lines = ['品名：黑磅布三文治', '厚度：0.8mm', '手感：加硬', '底布：磅布']
        self.assertFalse(self._needs(lines))

    def test_blank_line_triggers(self):
        lines = ['品名：磅布三文治', '', '手感：中性', '底布：磅布']
        self.assertTrue(self._needs(lines))

    def test_fewer_than_four_lines_triggers(self):
        self.assertTrue(self._needs(['品名：磅布三文治', '厚度：1.2mm', '手感：中性']))

    def test_missing_decimal_thickness_triggers(self):
        lines = ['品名：磅布三文治', '厚度：1', '手感：中性', '底布：磅布']
        self.assertTrue(self._needs(lines))

    def test_unknown_product_name_triggers(self):
        lines = ['品名：崂州二文石磅布三文治', '厚度：0.8mm', '手感：中性', '底布：磅布']
        self.assertTrue(self._needs(lines))

    def test_truncated_product_name_triggers(self):
        lines = ['品名：磅布三文', '厚度：1.2mm', '手感：中性', '底布：磅布']
        self.assertTrue(self._needs(lines))

    def test_missing_product_row_triggers(self):
        lines = ['厚度：1.2mm', '手感：中性', '底布：磅布', '备注：无']
        self.assertTrue(self._needs(lines))

    def test_none_or_empty_triggers(self):
        self.assertTrue(self._needs(None))
        self.assertTrue(self._needs([]))


class FormNolinesBandGatingTests(unittest.TestCase):
    """2026-12-16: `_extract_form_lines_raw` 的 6 带按需补跑单测。

    4 带 + 整图合并后已完整（`_form_lines_complete`）→ 不再跑 6 带；
    仍残缺 → 才补 6 带（6 次 OCR）。
    """

    COMPLETE = ['品名：磅布三文治', '厚度：1.2mm', '手感：中性', '底布：磅布']

    def _run(self, first_lines):
        eng = PaddleOCREngine.__new__(PaddleOCREngine)
        eng._ocr = MagicMock(name='_ocr')
        eng._ocr.ocr = MagicMock()
        img = __import__('numpy').zeros((200, 300, 3), dtype='uint8')

        box = [[0, 0], [10, 0], [10, 10], [0, 10]]

        def fake_ocr(arr, cls=True):
            # 整图 ROI 高 200；band 切片都短于整图
            txt = 'F' if arr.shape[0] == img.shape[0] else 'B'
            return [[[box, [txt, 0.9]]]]

        band_rows = []
        cluster_items = []

        def fake_bands(gray, nrows):
            band_rows.append(nrows)
            step = img.shape[0] // nrows
            return [(i * step, (i + 1) * step) for i in range(nrows)]

        def fake_cluster(items, nrows, gray, w, h):
            cluster_items.append(len(items))
            if len(items) <= 4:
                return first_lines, [0.9] * len(first_lines)
            return self.COMPLETE, [0.9] * 4

        eng._ocr.ocr.side_effect = fake_ocr
        with patch('blueprints.ocr_engine._PRODUCT_NAME_FREQ', []), \
             patch('blueprints.ocr_engine._load_product_names',
                   return_value=['黑磅布三文治', '白磅布三文治', '纯胶']), \
             patch('blueprints.ocr_engine._text_roi',
                   return_value=(0, 200, 0, 300)), \
             patch('blueprints.ocr_engine._form_row_bands',
                   side_effect=fake_bands), \
             patch.object(eng, '_cluster_items_to_rows',
                          side_effect=fake_cluster):
            lines, _confs = eng._extract_form_lines_raw(img, eng._ocr)
        return lines, eng._ocr.ocr.call_count, band_rows, cluster_items

    def test_complete_result_skips_fine_bands(self):
        lines, call_count, band_rows, cluster_items = self._run(self.COMPLETE)
        self.assertEqual(lines, self.COMPLETE)
        self.assertEqual(band_rows, [4], '完整结果不应再跑 6 带')
        self.assertEqual(cluster_items, [4])
        self.assertEqual(call_count, 5, '4 带(4) + 整图(1) = 5 次 OCR')

    def test_incomplete_result_retries_with_fine_bands(self):
        incomplete = ['品名：磅布三文治', '', '手感：中性', '底布：磅布']
        lines, call_count, band_rows, cluster_items = self._run(incomplete)
        self.assertEqual(lines, self.COMPLETE)
        self.assertEqual(band_rows, [4, 6], '残缺结果才补 6 带')
        self.assertEqual(cluster_items, [4, 10], '补跑时用 4 带+6 带合并重聚类')
        self.assertEqual(call_count, 11, '4 带(4) + 整图(1) + 6 带(6) = 11 次 OCR')


class FormNolinesFullImageFallbackTests(unittest.TestCase):
    """2026-12-25: form_nolines 全空结果 → 默认整图 OCR 兜底单测。

    根因（订单 TD-2026-12-25-007 / image 11903、11909）：明细「黑/白磅布三文治」
    走 form_nolines（4 带分行 + 按 4 行聚类），但实物是 2×2 横版表格
    （「18P磅布三文治中硬 / 1.0黑色」），分行聚类全空输出 '\\n\\n\\n'。
    """

    BOX = [[0, 0], [10, 0], [10, 10], [0, 10]]

    def _make_engine(self):
        engine = PaddleOCREngine.__new__(PaddleOCREngine)
        engine._ocr = MagicMock(name='_ocr')
        engine._wrinkle_ocr = None
        return engine

    def test_empty_form_lines_falls_back_to_full_image(self):
        engine = self._make_engine()
        img = MagicMock(name='np_orig')
        engine._extract_form_lines = MagicMock(return_value=(['', '', '', ''], [1.0] * 4))
        engine._form_nolines_glare_fallback = MagicMock(
            return_value=(['', '', '', ''], [1.0] * 4))
        engine._ocr.ocr.return_value = [[
            [self.BOX, ['品名：', 0.99]],
            [self.BOX, ['18P磅布三文治中硬', 0.98]],
            [self.BOX, ['规格：', 0.99]],
            [self.BOX, ['1.2白色', 0.99]],
        ]]

        lines, confs = engine._run_ocr_lines(
            'form_nolines', img, img, 0, '白磅布三文治')

        self.assertEqual(lines, ['品名：', '18P磅布三文治中硬', '规格：', '1.2白色'])
        self.assertAlmostEqual(sum(confs) / len(confs), 0.9875)
        self.assertEqual(engine._ocr.ocr.call_count, 1,
                         '全空时只应补跑一次默认整图 OCR')

    def test_nonempty_form_lines_skips_full_image(self):
        engine = self._make_engine()
        img = MagicMock(name='np_orig')
        orig = (['品名：磅布三文治', '厚度：1.0mm', '手感：中性', '底布：磅布'],
                [0.99] * 4)
        engine._extract_form_lines = MagicMock(return_value=orig)
        engine._form_nolines_glare_fallback = MagicMock(return_value=orig)

        lines, confs = engine._run_ocr_lines(
            'form_nolines', img, img, 0, '黑磅布三文治')

        self.assertEqual(lines, orig[0])
        self.assertEqual(confs, orig[1])
        engine._ocr.ocr.assert_not_called()

    def test_full_image_fallback_failure_keeps_original(self):
        engine = self._make_engine()
        img = MagicMock(name='np_orig')
        engine._extract_form_lines = MagicMock(return_value=(['', '', '', ''], [1.0] * 4))
        engine._form_nolines_glare_fallback = MagicMock(
            return_value=(['', '', '', ''], [1.0] * 4))
        engine._ocr.ocr.side_effect = RuntimeError('ocr down')

        lines, confs = engine._run_ocr_lines(
            'form_nolines', img, img, 0, '黑磅布三文治')

        self.assertEqual(lines, ['', '', '', ''])
        self.assertEqual(confs, [1.0] * 4)



if __name__ == '__main__':
    unittest.main()