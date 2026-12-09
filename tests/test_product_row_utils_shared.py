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
  · 静态断言:三页都引入了共享脚本,且各自保留本地的图标函数
    (图标是各页既有的可见口径,不属重构范围 —— 不在本次统一)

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
    """出货/入库的核心计算函数已改成薄包装(不再各页复制一份实现)。"""
    for name in ('shipping-records.html', 'inbound-records.html'):
        src = _tpl(name)
        for fn in ('findPieceConversion', 'checkPieceMismatch', 'extractPiecesFromRemark',
                   'getPieceHint', 'calcPieceQuantity', 'autoFillQtyFromRemark'):
            assert 'ProductRowUtils.%s' % fn in src, '%s 未委托 ProductRowUtils.%s' % (name, fn)
        assert 'ProductRowUtils.refreshRemarkSummary' in src, (
            '%s 未委托 ProductRowUtils.refreshRemarkSummary' % name
        )


def test_icons_stay_page_local():
    """图标函数仍各页本地保留 —— 这是各页既有的可见口径,不由共享模块统一。

    出货=❌/💡 + ❌,入库=❌/💡 + ⚠️,装柜(共享)=⚠️/ℹ️ + ⚠️。
    """
    shipping = _tpl('shipping-records.html')
    inbound = _tpl('inbound-records.html')
    # 出货:自己的图标实现还在,且没被共享模块接管
    assert "return '❌ ';" in shipping, '出货页 mismatchIcon 图标口径变了'
    assert 'title="数量异常">❌<' in shipping, '出货页 invalidQtyIcon 图标口径变了'
    # 入库:自己的图标实现还在
    assert "return '❌ ';" in inbound, '入库页 mismatchIcon 图标口径变了'
    assert 'title="数量异常">⚠️<' in inbound, '入库页 invalidQtyIcon 图标口径变了'
    # 三页都不把图标委托给共享模块(共享模块的 ⚠️/ℹ️ 是装柜口径)
    for name, src in (('shipping-records.html', shipping), ('inbound-records.html', inbound)):
        assert 'ProductRowUtils.mismatchIcon' not in src, '%s 不应委托图标函数' % name
        assert 'ProductRowUtils.invalidQtyIcon' not in src, '%s 不应委托图标函数' % name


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
