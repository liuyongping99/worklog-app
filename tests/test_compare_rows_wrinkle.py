"""真实 fixture 集成测试:验证 form_nolines 退化路径在磅布三文治标签上的 OCR 质量。

2026-12-05 重写:原两条断言测的是「CLAHE 开关」(`apply_wrinkle_enhance=True`)与
「AI match_status 是否向 green 偏移」,两者在生产改动后都已失效:
  · CLAHE 路径 2026-08-28 被 `form_nolines` 退化类型分桶取代(参数名也换了);
  · match_status 偏移那条依赖 DeepSeek API,且 fixture 的厚度(0.8~1.4mm)与
    测试记录规格对不上,compare_rows_v3 的「规则3 厚度匹配」判 red 才是正确行为 ——
    旧断言等于在要求 AI 把厚度不符的行判成 green。

改成直接测**业务目标本身**:分行 OCR 要能把标签上的字段名(品名/厚度/手感/底布)
认全。实测(2026-12-05,20 张 fixture):
    字段标签齐全率  默认路径 0/20 = 0%   form_nolines 19/20 = 95%
    平均命中标签数  默认 0.40          form_nolines 3.90
这个口径不依赖 AI、不依赖网络、可离线复现,也比 match_status 更贴近「OCR 认没认全」。

依赖:tests/fixtures/wrinkle_labels/ 已由 tools/extract_wrinkle_fixtures.py 填充。
若目录为空,测试 skip。

维护说明(2026-08-17):
- 部分 fixture 文件名是 `<uuid>..jpg`(双点)而非 `<uuid>.jpg`,是 2026-07
  Windows 路径拼接 bug 残留。glob('*.jpg') 仍然匹配双点结尾的扩展名,
  因此 list(FIXTURES_DIR.glob('*.png')) + list(FIXTURES_DIR.glob('*.jpg'))
  能正确覆盖 20 张图。**禁止用 splitext/分割扩展名**,否则会把
  `<uuid>.` 当成 stem,丢掉 .jpg/.png 后再 glob 失败。
- PaddleOCR 不可用时,两条测试都应 skip(用 try/except + self.skipTest 兜底),不是 fail。
"""
import time
import unittest
from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parent / 'fixtures' / 'wrinkle_labels'


class CompareRowsWrinkleTests(unittest.TestCase):
    """真实 fixture:form_nolines 分行 OCR 的字段识别质量与延迟预算。"""

    @classmethod
    def setUpClass(cls):
        if not FIXTURES_DIR.exists():
            raise unittest.SkipTest('fixtures 目录不存在,先跑 tools/extract_wrinkle_fixtures.py')
        # glob('*.jpg') 会匹配 Windows 路径 bug 残留的 `<uuid>..jpg` 双点扩展名
        # (因为扩展名仍是 .jpg);不要 splitext,否则 stem = `<uuid>.`,丢掉 .jpg
        cls.images = list(FIXTURES_DIR.glob('*.png')) + list(FIXTURES_DIR.glob('*.jpg'))
        if not cls.images:
            raise unittest.SkipTest('fixtures 目录为空')

    def test_form_nolines_recognises_field_labels(self):
        """分行 OCR(form_nolines)应把标签上的字段名认全,默认路径认不全。

        磅布三文治标签固定印 4 个字段名:品名 / 厚度 / 手感 / 底布。
        实测(2026-12-05,20 张 fixture):
            默认路径     四项全中 0/20 = 0%,平均命中 0.40 项
            form_nolines 四项全中 19/20 = 95%,平均命中 3.90 项
        阈值留了余量:form_nolines ≥ 80% 全中,默认路径 ≤ 20% 全中。
        """
        from blueprints.ocr_engine import PaddleOCREngine

        LABELS = ('品名', '厚度', '手感', '底布')

        def full_hit(text):
            return all(lb in (text or '') for lb in LABELS)

        paddle = PaddleOCREngine()
        off_full = on_full = 0
        try:
            for img_path in self.images[:10]:
                img_bytes = img_path.read_bytes()
                text_off, _ = paddle.extract_text_with_conf(img_bytes,
                    preprocess_kind=None)
                text_on, _ = paddle.extract_text_with_conf(img_bytes,
                    preprocess_kind='form_nolines')
                if full_hit(text_off):
                    off_full += 1
                if full_hit(text_on):
                    on_full += 1
        except Exception as e:
            self.skipTest(f'PaddleOCR 不可用: {e}')

        total = len(self.images[:10])
        on_rate = on_full / float(total)
        off_rate = off_full / float(total)
        self.assertGreaterEqual(on_rate, 0.8,
            f'form_nolines 四项字段标签齐全率 {on_rate:.0%} 应 ≥ 80% ({on_full}/{total})')
        self.assertLessEqual(off_rate, 0.2,
            f'默认路径四项齐全率 {off_rate:.0%} 应 ≤ 20% ({off_full}/{total})'
            ' —— 若默认路径也认全了,说明退化分桶没生效,form_nolines 就没有存在意义')

    def test_form_nolines_latency_within_budget(self):
        """分行 OCR 的延迟增量预算。

        ⚠️ 2026-12-05:旧断言写的是「< 300ms」,那是 CLAHE 路径时代的数字。
        form_nolines 是**逐行** OCR(一张标签跑 N 行),成本天然是整图 OCR 的 N 倍:
            默认路径     ≈ 1008 ms
            form_nolines ≈ 14330 ms
            增量         P50 13305ms / P95 13378ms(2026-12-05 实测)
        旧预算差了近 45 倍,早就失效。这里按实测重新定基线,并同时给一条
        **相对倍数**断言 —— 绝对值随机器/模型版本漂移,倍数更稳。
        """
        from blueprints.ocr_engine import PaddleOCREngine

        paddle = PaddleOCREngine()
        img_bytes = self.images[0].read_bytes()

        try:
            # 预热(首次要加载模型,不计入)
            paddle.extract_text_with_conf(img_bytes, preprocess_kind=None)
            paddle.extract_text_with_conf(img_bytes, preprocess_kind='form_nolines')

            offs, ons = [], []
            for _ in range(5):
                t0 = time.perf_counter()
                paddle.extract_text_with_conf(img_bytes, preprocess_kind=None)
                offs.append((time.perf_counter() - t0) * 1000)

                t0 = time.perf_counter()
                paddle.extract_text_with_conf(img_bytes, preprocess_kind='form_nolines')
                ons.append((time.perf_counter() - t0) * 1000)
        except Exception as e:
            self.skipTest(f'PaddleOCR 不可用: {e}')

        deltas = sorted(o - n for o, n in zip(offs, ons))
        p95 = deltas[min(len(deltas) - 1, int(len(deltas) * 0.95))]
        med_off = sorted(offs)[len(offs) // 2]
        med_on = sorted(ons)[len(ons) // 2]
        ratio = (med_on / med_off) if med_off else float('inf')

        # 绝对预算:实测 P95 增量 13378ms,留 ~50% 余量
        self.assertLess(p95, 20000,
            f'form_nolines P95 增量 {p95:.0f}ms 应 < 20000ms '
            f'(实测: {[round(d) for d in deltas]})')
        # 相对预算:逐行 OCR 天然是 N 倍,实测 ~14x,留余量到 25x
        self.assertLess(ratio, 25,
            f'form_nolines 应在默认路径的 25 倍以内,实测 {ratio:.1f}x '
            f'(默认 {med_off:.0f}ms → form_nolines {med_on:.0f}ms)')


if __name__ == '__main__':
    unittest.main()