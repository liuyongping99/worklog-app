# -*- coding: utf-8 -*-
"""ocr_engine 拆分第 5 步（引擎层外迁）的布局契约。

背景（2026-12-10）：
    ocr_engine.py 2958 行 → 门面 1181 行，五个引擎类迁到 blueprints/ocr/engines/。
    拆分带来三类**静默失效**风险，本文件逐条锁死：

    1. **工厂必须留在门面**：`get_ocr_engine()` 按门面模块全局名字查类，
       测试 `patch('blueprints.ocr_engine.PaddleOCREngine')` 才生效。
       工厂一旦挪进子模块，其 globals 变成子模块的 → patch 白打，测试假绿。
    2. **PaddleOCREngine 必须留在门面**：本机大量
       `patch('blueprints.ocr_engine.np' / 'Image' / '_resize_if_needed' / '_ensure_model')`
       以它为作用对象。
    3. **子模块禁止在模块顶层 import 门面**：会造成
       ocr_engine → engines.x → ocr_engine 循环导入（函数体内延迟导入是允许的，
       如 DeepSeekEngine.__init__ 取 PaddleOCREngine、fallback 取 MiniMaxEngine）。

    改完布局后跑本文件：任一条红都说明拆分方式破坏了 patch/导入契约，不要绕过。
"""
import ast
import os
import unittest
from unittest.mock import patch

import blueprints.ocr_engine as facade

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINES_DIR = os.path.join(ROOT, 'blueprints', 'ocr', 'engines')


class EngineLayoutContractTests(unittest.TestCase):
    """引擎外迁后仍须成立的布局契约。"""

    def test_engine_classes_live_in_submodules(self):
        """五个引擎类应定义在 engines/ 子模块（拆分生效，不是复制粘贴到两处）。"""
        expect = {
            'MoonshotEngine': 'blueprints.ocr.engines.moonshot',
            'DeepSeekEngine': 'blueprints.ocr.engines.deepseek',
            'MiniMaxEngine': 'blueprints.ocr.engines.minimax',
            'PaddleOCRMiniMaxEngine': 'blueprints.ocr.engines.paddle_minimax',
        }
        for name, module in expect.items():
            cls = getattr(facade, name)
            self.assertEqual(cls.__module__, module,
                             f'{name} 应定义在 {module}，实际 {cls.__module__}')

    def test_paddleocr_stays_in_facade(self):
        """PaddleOCREngine 必须留在门面：它是 np/Image/_ensure_model 等打桩的作用对象。"""
        self.assertEqual(facade.PaddleOCREngine.__module__, 'blueprints.ocr_engine',
                         'PaddleOCREngine 不能外迁，否则 facade patch 失效')

    def test_factory_stays_in_facade(self):
        """get_ocr_engine 必须留在门面：它按门面全局名字查类，patch 类才有意义。"""
        self.assertEqual(facade.get_ocr_engine.__module__, 'blueprints.ocr_engine')

    def test_facade_reexport_is_same_object(self):
        """门面 re-export 必须是**同一对象**，不能是副本（is 比较，不是 ==）。"""
        from blueprints.ocr.engines import deepseek as ds
        from blueprints.ocr.engines import minimax as mx
        from blueprints.ocr.engines import moonshot as ms
        from blueprints.ocr.engines import paddle_minimax as pm
        self.assertIs(facade.DeepSeekEngine, ds.DeepSeekEngine)
        self.assertIs(facade.MiniMaxEngine, mx.MiniMaxEngine)
        self.assertIs(facade.MoonshotEngine, ms.MoonshotEngine)
        self.assertIs(facade.PaddleOCRMiniMaxEngine, pm.PaddleOCRMiniMaxEngine)

    def test_factory_honors_patched_engine_class(self):
        """patch 门面里的引擎类，get_ocr_engine 必须返回该 mock（缓存需旁路）。"""
        saved = dict(facade._engine_cache)
        facade._engine_cache.clear()
        try:
            with patch('blueprints.ocr_engine.MoonshotEngine') as MockCls:
                inst = facade.get_ocr_engine('moonshot')
                MockCls.assert_called_once_with()
                self.assertIs(inst, MockCls.return_value)
        finally:
            facade._engine_cache.clear()
            facade._engine_cache.update(saved)

    def test_engines_do_not_import_facade_at_module_level(self):
        """engines/*.py 顶层不得 import 门面（避免循环导入）；函数体内延迟导入允许。"""
        offenders = []
        for fname in sorted(os.listdir(ENGINES_DIR)):
            if not fname.endswith('.py'):
                continue
            path = os.path.join(ENGINES_DIR, fname)
            with open(path, encoding='utf-8') as f:
                tree = ast.parse(f.read(), filename=path)
            for node in tree.body:  # 只看模块顶层，不看函数体
                if isinstance(node, ast.ImportFrom) and node.module == 'blueprints.ocr_engine':
                    offenders.append(f'{fname}:{node.lineno}')
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == 'blueprints.ocr_engine':
                            offenders.append(f'{fname}:{node.lineno}')
        self.assertEqual(offenders, [],
                         f'engines/ 顶层不得 import 门面，违规：{offenders}')

    def test_prompt_text_lives_in_deepseek_module(self):
        """提示词文本只在 engines/deepseek.py：门面若又出现定义，说明有人抄回去了。"""
        with open(os.path.join(ROOT, 'blueprints', 'ocr_engine.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertNotIn('COMPARE_PROMPT = (', src,
                         'COMPARE_PROMPT 定义应在 engines/deepseek.py，门面不该再有')
        self.assertTrue(facade.DeepSeekEngine.COMPARE_PROMPT)


if __name__ == '__main__':
    unittest.main()
