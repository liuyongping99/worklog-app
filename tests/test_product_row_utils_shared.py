# -*- coding: utf-8 -*-
"""共享商品行工具(static/js/product_row_utils.js)的行为契约测试。

2026-12-05 出货/入库两页接入共享模块时,共享模块里暴露出 4 个既有缺陷
(它们从 2026-08 引入共享模块起就一直存在,只是出货/入库还没走共享路径,
所以没人看见)。本文件把这些行为钉死,防止回归。

覆盖:
  · jsdom 冒烟(node tests/render_product_row_summary.js):
      1. refreshRemarkSummary('row-after-table') 的「明细支数」不能出现双「支」
      2. 汇总行文案与三页服务端渲染一致(📊 + 全角冒号 + 「散码」)
      3. getUnitHint 的「支+码」之间必须有加号
      4. autoFillQtyFromRemark 要认得出 input[data-field="product_name"]
  · 静态断言:三页都引入共享脚本并调用 installPageHelpers 安装全局函数
    (2026-12-17 起图标也统一由共享模块提供 ⚠️/ℹ️,页面不再各写一份)

运行: python -m pytest tests/test_product_row_utils_shared.py -v
"""
import io
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHARED_JS = os.path.join(ROOT, 'static', 'js', 'product_row_utils.js')
NODE_SCRIPT = os.path.join(ROOT, 'tests', 'render_product_row_summary.js')

TEMPLATES = {
    'shipping-records.html': 'row-after-table',
    'inbound-records.html': 'row-after-table',
    'loading-orders.html': 'tbody-tr',
}

_NODE = shutil.which('node')


def _tpl(name):
    return io.open(os.path.join(ROOT, 'templates', name), encoding='utf-8').read()


# ── jsdom 行为契约 ──────────────────────────────────────────────────────
@pytest.mark.skipif(_NODE is None, reason='node 不在 PATH 中,跳过 jsdom 冒烟')
def test_shared_module_behaviour_node():
    """共享模块行为契约(汇总行文案 / getUnitHint 加号 / autoFill 选择器)。"""
    env = os.environ.copy()
    env['NODE_NO_WARNINGS'] = '1'
    proc = subprocess.run(
        [_NODE, NODE_SCRIPT],
        capture_output=True,
        cwd=ROOT,
        env=env,
    )
    out = proc.stdout.decode('utf-8', errors='replace')
    err = proc.stderr.decode('utf-8', errors='replace')
    assert proc.returncode == 0, (
        'render_product_row_summary.js 退出码 %d\nSTDOUT:\n%s\nSTDERR:\n%s'
        % (proc.returncode, out, err)
    )
    assert '通过' in out, 'node 脚本未输出通过标记:\n%s' % out


# ── 静态契约 ────────────────────────────────────────────────────────────
def test_all_three_pages_load_shared_module():
    """三页都引入共享脚本,且引用方式一致(url_for 而非硬编码路径)。"""
    for name in TEMPLATES:
        src = _tpl(name)
        assert 'product_row_utils.js' in src, '%s 未引入共享工具' % name
        assert "url_for('static', filename='js/product_row_utils.js')" in src, (
            '%s 的共享脚本引用应走 url_for' % name
        )


def test_shipping_and_inbound_delegate_to_shared():
    """2026-12-17 起核心计算函数由 installPageHelpers 一次性挂到 window。

    旧断言要求模板里逐行写 `ProductRowUtils.fn(...)` 薄包装；安装器改为集中挂载后
    这些包装已删除，契约改验「页面调用安装器 + 共享模块确实导出这些函数」。
    """
    shared = io.open(SHARED_JS, encoding='utf-8').read()
    for name in ('shipping-records.html', 'inbound-records.html'):
        src = _tpl(name)
        assert 'ProductRowUtils.installPageHelpers({' in src, '%s 未调用共享安装器' % name
        assert 'unitList:' in src, '%s 未给安装器传 unitList' % name
    for fn in ('findPieceConversion', 'checkPieceMismatch', 'extractPiecesFromRemark',
               'getPieceHint', 'calcPieceQuantity', 'autoFillQtyFromRemark',
               'refreshRemarkSummary'):
        assert fn in shared, '共享模块缺少 %s' % fn


def test_icons_stay_page_local():
    """保留测试名以兼容 CI manifest；语义已随 2026-12-17 拍板更新。

    图标不再各页本地保留 —— 出货 ❌/💡、入库 ❌ 已统一收敛为共享实现的 ⚠️/ℹ️。
    这里改为断言：三页不再本地定义图标函数，共享模块提供统一实现。
    """
    shared = io.open(SHARED_JS, encoding='utf-8').read()
    assert 'function mismatchIcon' in shared, '共享模块缺少 mismatchIcon'
    assert 'function invalidQtyIcon' in shared, '共享模块缺少 invalidQtyIcon'
    assert '⚠️' in shared and 'ℹ️' in shared, '共享模块图标口径不是 ⚠️/ℹ️'
    for name in TEMPLATES:
        src = _tpl(name)
        assert 'function mismatchIcon' not in src, '%s 仍保留本地 mismatchIcon' % name
        assert 'function invalidQtyIcon' not in src, '%s 仍保留本地 invalidQtyIcon' % name


def test_shared_module_has_no_stale_wording():
    """共享模块里不能再残留「零码」和半角冒号文案(要跟三页服务端渲染一致)。"""
    src = io.open(SHARED_JS, encoding='utf-8').read()
    assert '零码' not in src, "共享模块还残留「零码」,应为「散码」"
    assert '备注支数:' not in src, '共享模块汇总行还是半角冒号文案'
    assert '明细支数:' not in src, '共享模块汇总行还是半角冒号文案'
    # 「支+码」的加号不能丢
    assert "'支+' + (Math.round(remainder * 100) / 100) + '码'" in src, (
        '共享模块 getUnitHint 丢了「支+码」的加号'
    )


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-v']))
