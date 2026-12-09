"""API Key 必须**调用时**读 env —— 不能在 import 时冻结(2026-12-06 回归护栏)

起因:
  blueprints/ocr_engine.py 早期在类体里写 `API_KEY = os.environ.get('XXX_API_KEY', '')`,
  那是**模块导入时**求值一次。而 .env 是 app.py 里 load_dotenv() 加载的,
  只要有模块先于 app.py 导入 blueprints.ocr_engine
  (典型: tests/conftest.py 在收集期 `from blueprints.ocr_engine import _engine_cache`),
  拿到的就是**永久的空串**。

  实际后果(2026-12-06 实测):
    - tests/regression/test_compare_prompt_order575.py 单独跑 → 4 skipped
    - 跟在别的测试后面跑 → 不 skip → 真调 DeepSeek → `Bearer ` 空 token → 4 errors
    - 整个套件永远测不到真实 DeepSeek 路径

修法: ocr_engine 用 _EnvApiKey 描述符,每次访问都读当前 env。
本文件锁住这个行为,防止有人改回类属性写法。
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from blueprints.ocr_engine import (  # noqa: E402
    DeepSeekEngine, MiniMaxEngine, MoonshotEngine, _EnvApiKey,
)


class ApiKeyLazyLoadTests(unittest.TestCase):
    """三个引擎的 API_KEY 都必须是惰性读取。"""

    def test_engine_api_key_is_descriptor_not_frozen_string(self):
        """类属性必须还是描述符,不能是 import 时求值的字符串。"""
        for engine in (MoonshotEngine, DeepSeekEngine, MiniMaxEngine):
            with self.subTest(engine=engine.__name__):
                self.assertIsInstance(
                    engine.__dict__['API_KEY'], _EnvApiKey,
                    f'{engine.__name__}.API_KEY 被改成普通字符串了 —— '
                    '会在 import 时冻结 env,恢复惰性读取')

    def test_api_key_reads_env_at_access_time(self):
        """改 env 后立刻能读到新值(不重启进程)。"""
        for engine, env_name in (
            (MoonshotEngine, 'MOONSHOT_API_KEY'),
            (DeepSeekEngine, 'DEEPSEEK_API_KEY'),
            (MiniMaxEngine, 'MINIMAX_API_KEY'),
        ):
            with self.subTest(engine=engine.__name__):
                with mock.patch.dict(os.environ, {env_name: 'sk-lazy-check'}):
                    self.assertEqual(engine.API_KEY, 'sk-lazy-check')
                    self.assertEqual(engine().API_KEY, 'sk-lazy-check')
                with mock.patch.dict(os.environ, {env_name: ''}):
                    self.assertEqual(engine.API_KEY, '')

    def test_api_key_absent_env_returns_empty_string(self):
        """env 里没有该 key 时返回空串(而不是抛异常/None)。"""
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(DeepSeekEngine.API_KEY, '')
            self.assertEqual(DeepSeekEngine().API_KEY, '')

    def test_patch_object_class_attribute_still_works(self):
        """mock.patch.object(Engine, 'API_KEY', ...) 仍可用且退出后还原描述符。

        其它测试(test_deepseek_ai_recognize 等)依赖这个写法。
        """
        with mock.patch.object(DeepSeekEngine, 'API_KEY', 'sk-test-fake-key'):
            self.assertEqual(DeepSeekEngine.API_KEY, 'sk-test-fake-key')
            self.assertEqual(DeepSeekEngine().API_KEY, 'sk-test-fake-key')
        # 退出后必须还原成描述符,而不是把真 key 写死成类属性
        self.assertIsInstance(DeepSeekEngine.__dict__['API_KEY'], _EnvApiKey)

    def test_instance_level_assignment_still_shadows(self):
        """实例级赋值(mock_engine.API_KEY = 'sk-fake')仍能遮蔽描述符。"""
        engine = DeepSeekEngine()
        engine.API_KEY = 'sk-instance-override'
        self.assertEqual(engine.API_KEY, 'sk-instance-override')


if __name__ == '__main__':
    unittest.main()
