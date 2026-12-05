"""过账后放行按钮的前端静态断言 —— 三页模板的 data-posted / CSS 顺序 / 按钮 class。

为什么用静态断言而不是 jsdom：
  · 关键点是「CSS 顺序」（.posted-allow 必须排在 .lock-hide 之后）——
    静态断言能直接断言这个顺序，比 jsdom 更直接。
  · 按钮显隐的实际行为由 Task 5 的 jsdom 脚本覆盖。

⚠️ 三个模板各自独立检查，不能只查一页。
"""
import re
from pathlib import Path

import pytest

TEMPLATES = {
    'shipping': 'templates/shipping-records.html',
    'inbound': 'templates/inbound-records.html',
    'loading': 'templates/loading-orders.html',
}


@pytest.mark.parametrize('name', ['shipping', 'inbound', 'loading'])
def test_group_root_has_data_posted(name):
    src = Path(TEMPLATES[name]).read_text(encoding='utf-8')
    assert 'data-posted=' in src, f'{name} 模板缺少 data-posted 属性'
    m = re.search(r'data-posted="\{\{[^}]*\}\}"', src)
    assert m, 'data-posted 必须用 Jinja 表达式渲染'
    assert 'has_live_posting' in m.group(0), \
        'data-posted 必须取 sp.has_live_posting（与 A6 守卫同口径）'


@pytest.mark.parametrize('name', ['shipping', 'inbound', 'loading'])
def test_posted_allow_css_rule_after_lock_hide(name):
    """CSS 顺序硬要求：两条规则都带 !important，源顺序决定胜负。"""
    src = Path(TEMPLATES[name]).read_text(encoding='utf-8')
    lock = src.find('.lock-hide { display: none !important; }')
    posted = src.find('.posted-allow')
    assert lock >= 0, '找不到 .lock-hide 规则'
    assert posted >= 0, '找不到 .posted-allow 规则'
    assert posted > lock, \
        '.posted-allow 规则必须排在 .lock-hide 规则之后（否则放行不生效）'
    assert re.search(r'data-posted="1"\]\s*\.posted-allow', src), \
        '.posted-allow 规则必须限定在 data-posted="1" 上'


@pytest.mark.parametrize('name', ['shipping', 'inbound', 'loading'])
def test_note_and_image_buttons_have_posted_allow(name):
    """备注与图片按钮必须带 posted-allow；其它按钮不得带。"""
    src = Path(TEMPLATES[name]).read_text(encoding='utf-8')
    # 只看**按钮标记行**(含 class="..." 的 HTML),不看 CSS 规则行 ——
    # CSS 那行也含 'posted-allow' 但它是样式,不是按钮
    lines = [l for l in src.splitlines()
             if 'posted-allow' in l and 'class="' in l]
    assert lines, f'{name} 模板没有任何 posted-allow 按钮标记'
    for l in lines:
        assert '📝' in l or '图片' in l, f'只有备注与图片按钮可以放行: {l.strip()[:80]}'
    # CSS 规则本身必须存在(在按钮之外)
    assert '.posted-allow' in src, f'{name} 模板缺少 .posted-allow CSS 规则'
