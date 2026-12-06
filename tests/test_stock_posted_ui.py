"""过账后放行按钮的前端静态断言 —— 三页模板的 data-posted / CSS 顺序 / 按钮 class。

为什么用静态断言而不是 jsdom：
  · 关键点是「CSS 顺序」（.posted-allow 必须排在 .lock-hide 之后）——
    静态断言能直接断言这个顺序，比 jsdom 更直接。
  · 按钮显隐的实际行为由 Task 5 的 jsdom 脚本覆盖。

⚠️ 三个模板各自独立检查，不能只查一页。

⚠️ 断言写「完整规则文本 / 完整 Jinja 表达式」而不是子串 —— 子串断言下功能整个死掉也全绿：
  ① CSS 选择器去掉 `.date-group` 前缀 → 特异性从 (0,3,0) 掉到 (0,2,0)，
     输给 `.date-group[data-locked="1"] .lock-hide`(0,3,0) / `.inbound-page …`(0,4,0) → 放行完全失效
  ② 声明改成 `display: none !important` → 放行反了
  ③ `data-posted="{{ '1' if sp.has_live_posting else '0' }}"` 写成 `{{ sp.has_live_posting }}`
     → Jinja 渲染成 "True"，`[data-posted="1"]` 永不匹配
"""
import re
from pathlib import Path

import pytest

TEMPLATES = {
    'shipping': 'templates/shipping-records.html',
    'inbound': 'templates/inbound-records.html',
    'loading': 'templates/loading-orders.html',
}

# 入库页整页作用域多一层 .inbound-page（特异性更高），前缀与另外两页不同
POSTED_ALLOW_RULE = {
    'shipping': r'\.date-group\[data-posted="1"\] \.posted-allow \{ display: inline-block !important; \}',
    'inbound': r'\.inbound-page \.date-group\[data-posted="1"\] \.posted-allow \{ display: inline-block !important; \}',
    'loading': r'\.date-group\[data-posted="1"\] \.posted-allow \{ display: inline-block !important; \}',
}

# 模板里属性用双引号包 Jinja 表达式、表达式内部用单引号 —— 照模板的实际写法断言
DATA_POSTED_EXPR = """data-posted="{{ '1' if sp.has_live_posting else '0' }}\""""


@pytest.mark.parametrize('name', ['shipping', 'inbound', 'loading'])
def test_group_root_has_data_posted(name):
    src = Path(TEMPLATES[name]).read_text(encoding='utf-8')
    assert DATA_POSTED_EXPR in src, (
        f'{name} 模板的 data-posted 必须写成 {DATA_POSTED_EXPR} —— '
        '直接渲染布尔值会得到 "True"，[data-posted="1"] 永不匹配'
    )
    # 必须挂在 **group 根标签本身**上：前端是
    #   querySelector('.date-group[data-order-id=…]').getAttribute('data-posted')
    # 挪到子元素上 → 根标签取到 null → 放行与过账态判断整个死掉,而这条断言仍会绿。
    m = re.search(
        r'<div[^>]*class="[^"]*\bdate-group\b[^"]*"[^>]*'
        + re.escape(DATA_POSTED_EXPR),
        src,
    )
    assert m, f'{name} 模板的 data-posted 必须写在 class 含 date-group 的那个根标签上'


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
    # 完整规则文本：选择器前缀（.date-group / .inbound-page）与声明（inline-block）都要在
    assert re.search(POSTED_ALLOW_RULE[name], src), (
        f'{name} 模板缺少完整的放行规则：{POSTED_ALLOW_RULE[name]}'
    )


@pytest.mark.parametrize('name', ['shipping', 'inbound', 'loading'])
def test_note_and_image_buttons_have_posted_allow(name):
    """备注与图片按钮必须带 posted-allow；其它按钮不得带。"""
    src = Path(TEMPLATES[name]).read_text(encoding='utf-8')
    # 只看**按钮标记行** —— 锚在 `<button` 上而不是 `class="`：
    # 将来一句同时含 'posted-allow' 与 class="..." 的解释性注释会误报。
    lines = [l for l in src.splitlines()
             if 'posted-allow' in l and '<button' in l]
    assert lines, f'{name} 模板没有任何 posted-allow 按钮标记'
    for l in lines:
        assert '📝' in l or '图片' in l, f'只有备注与图片按钮可以放行: {l.strip()[:80]}'
    # 两颗按钮必须都在（装柜页那颗 📷 图片 没有 inline style，最容易被漏掉）
    assert any('📝' in l for l in lines), f'{name} 模板缺少 📝 备注按钮的 posted-allow'
    assert any('图片' in l for l in lines), f'{name} 模板缺少 📷 图片按钮的 posted-allow'
    # CSS 规则本身必须存在（在按钮之外）
    assert '.posted-allow' in src, f'{name} 模板缺少 .posted-allow CSS 规则'
