# -*- coding: utf-8 -*-
"""L2 清单自身的完整性自检（2026-12-16 新增）。

背景
----
2026-12-15 10:45 的 commit 345fdcc 把
``tests/test_eco_pangburger_redstamp_routing.py`` 里的用例
``test_7p_eco_pangburger_keeps_form_nolines`` 改名为
``test_7p_eco_pangburger_routes_to_redstamp``（更正「7P 环保磅布三文治走
redstamp 而非 form_nolines」），但 ``tests/ci_manifest.txt`` 没同步。

⚠️ 危害不在"少跑一条"，而在 **pytest 遇到不存在的 nodeid 会 abort 整场收集**
（``ERROR: not found`` → ``no tests ran`` → 退出码 4）：
627 条清单一条都没跑，L2 闸门却以"红"呈现 —— 看起来像"有东西坏了"，
实际是"什么都没检查"。连续 9 次 push（12-15 10:45 → 12-16 18:38）都是这个状态。

所以本文件把「清单里的每条 nodeid 都真实存在」变成一条**常驻用例**：
清单漂移 → L2/L3 立刻红，且报的是"哪一行、哪个类、哪个方法不存在、候选名是什么"，
而不是 pytest 那句干巴巴的 "not found"。

校验逻辑本体在 ``tools/check_ci_manifest.py``（纯标准库，AST 静态解析，
不导入也不执行被测代码），这里用 importlib 加载它，避免逻辑写两遍。

为什么要有两个入口
------------------
* CI 的 L1/L2 workflow 里先跑 ``tools/check_ci_manifest.py`` → 漂移时
  **在 pytest 开跑之前**就停下，报错最直白（否则 pytest 只会说 not found）。
* 本文件把同一份校验带进 pytest → 即使有人改了 workflow、或者在本地/ L3
  跑全量，也能兜住。

两条入口共用 ``validate_manifest()``，结论永远一致。
"""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECKER_PATH = os.path.join(ROOT, 'tools', 'check_ci_manifest.py')


def _load_checker():
    """加载 tools/check_ci_manifest.py（它不是包，用 importlib 按路径加载）。"""
    spec = importlib.util.spec_from_file_location('_check_ci_manifest', CHECKER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestCiManifestIntegrity:
    """tests/ci_manifest.txt 的条目存在性自检。

    ⚠️ 类名必须以 ``Test`` 开头 —— pytest 默认只收集 ``Test*`` 的类，
    非 ``Test*`` 的类即使在清单里点名也会 "not found"。
    这与本文件要防的漂移是同一类错误，别改成别的名字。
    """

    def test_manifest_entries_all_exist(self):
        """清单里的每条 nodeid 都必须真实存在（文件 / 类 / 方法）。"""
        checker = _load_checker()
        result = checker.validate_manifest()

        assert not result['invalid'], (
            'tests/ci_manifest.txt 有 %d 条失效条目 —— 清单与代码已漂移。\n'
            'pytest 遇到不存在的 nodeid 会 abort 整场收集（no tests ran），\n'
            '导致 L2 闸门整场空转。失效明细：\n%s\n'
            '修法：把失效 nodeid 改成实际存在的名字，或重跑 '
            'scratchtools/_screen_ci_tests.py 重建清单。'
            % (
                len(result['invalid']),
                '\n'.join(
                    '  L%-5d %s\n        → %s%s' % (
                        it['lineno'], it['entry'], it['reason'],
                        ('\n        → 候选: %s' % ', '.join(it['suggestions']))
                        if it['suggestions'] else '',
                    )
                    for it in result['invalid']
                ),
            )
        )

    def test_manifest_has_entries(self):
        """清单不能是空的 —— 空清单会让 L2 "全绿"变成一句空话。"""
        checker = _load_checker()
        entries = checker.read_entries()
        assert len(entries) > 100, (
            'tests/ci_manifest.txt 只有 %d 条条目，明显异常（L2 闸门会形同虚设）'
            % len(entries))
