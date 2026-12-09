# -*- coding: utf-8 -*-
"""摆放图计数 JS 抽公共后的守门测试(2026-12-09)。

背景:
  出货/入库 用 static/js/placement_count.js,装柜另有一份几乎一样的
  static/js/loading_placement_count.js(API 前缀硬编码)。两者在
  「期望值口径 / 散码显隐 / 记录名填充」三处分叉,2026-12-09 合成一份公共模块。

本测试守两件事:
  一 · **结构契约**:三页引同一份 JS、API 前缀各页显式设置、旧副本不再存在、
      弹框元素齐全、服务端 dataset 属性三页都渲染。
  二 · **口径契约**:前端 parseRemark/computeExpectedZhi 的结果必须与
      Python 后端 _helpers.compute_placement_expected_zhi / parse_loose_yards
      **逐案一致** —— 这是这次合并真正要消灭的分叉。
"""
import io
import json
import os
import re
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

JS = os.path.join(ROOT, 'static', 'js', 'placement_count.js')
LEGACY_JS = os.path.join(ROOT, 'static', 'js', 'loading_placement_count.js')
PARITY_JS = os.path.join(ROOT, 'tests', 'placement_expected_parity.js')

PAGES = {
    '出货': ('templates/shipping-records.html', '/api/v1/shipping-orders'),
    '入库': ('templates/inbound-records.html', '/api/v1/inbound-orders'),
    '装柜': ('templates/loading-orders.html', '/api/v1/loading-orders'),
}


def read(path):
    with io.open(path, 'r', encoding='utf-8') as f:
        return f.read()


# ── 一 · 结构契约 ────────────────────────────────────────────────────

@pytest.mark.parametrize('page', sorted(PAGES))
def test_page_includes_shared_placement_js(page):
    """三页都必须引同一份 placement_count.js。"""
    rel, _ = PAGES[page]
    src = read(os.path.join(ROOT, rel.replace('/', os.sep)))
    assert '/static/js/placement_count.js' in src, f'{page} 页没引公共摆放图 JS'


@pytest.mark.parametrize('page', sorted(PAGES))
def test_page_has_no_legacy_placement_js(page):
    """三页都不得再引装柜专用副本(该文件已删除)。"""
    rel, _ = PAGES[page]
    src = read(os.path.join(ROOT, rel.replace('/', os.sep)))
    # 先剥掉 Jinja 注释({# ... #}),免得把「说明旧文件已删除」的注释当成引用
    src = re.sub(r'\{#.*?#\}', '', src, flags=re.S)
    hits = [ln for ln in src.splitlines() if 'loading_placement_count' in ln]
    assert not hits, f'{page} 页仍引用旧副本:{hits}'


def test_legacy_js_file_removed():
    """装柜专用副本文件必须已删除(否则又变成两份实现)。"""
    assert not os.path.exists(LEGACY_JS), \
        f'旧副本仍在:{LEGACY_JS} —— 三页必须共用同一份实现'


@pytest.mark.parametrize('page', sorted(PAGES))
def test_page_sets_api_prefix(page):
    """每页都要显式设 window.PLACEMENT_API(否则会打错端点)。"""
    rel, api = PAGES[page]
    src = read(os.path.join(ROOT, rel.replace('/', os.sep)))
    assert 'window.PLACEMENT_API' in src, f'{page} 页没设 window.PLACEMENT_API'
    # 入库页用模板变量 api_prefix,出货/装柜写字面量
    if api in src:
        assert api in src
    else:
        assert re.search(r'window\.PLACEMENT_API\s*=\s*\{\{\s*api_prefix', src), \
            f'{page} 页的 PLACEMENT_API 既不是 {api} 也没用 api_prefix'


def test_shared_js_has_no_hardcoded_scope():
    """公共 JS 里不得硬编码任何业务前缀(否则换页就 404)。"""
    src = read(JS)
    for scope in ('loading-orders', 'inbound-orders', 'shipping-orders'):
        # 只允许出现在注释里,不允许出现在代码里
        code_only = re.sub(r'//.*', '', src)
        assert scope not in code_only, f'公共 JS 里硬编码了 {scope}'


def test_shared_js_reads_window_api():
    """公共 JS 必须从 window.PLACEMENT_API 取 API 前缀。"""
    src = read(JS)
    assert 'window.PLACEMENT_API' in src


@pytest.mark.parametrize('page', sorted(PAGES))
def test_page_includes_shared_modal(page):
    """三页共用同一个弹框 include。"""
    rel, _ = PAGES[page]
    src = read(os.path.join(ROOT, rel.replace('/', os.sep)))
    assert "_placement_count_modal.html" in src, f'{page} 页没 include 共用弹框'


def test_shared_modal_has_required_ids():
    """共用弹框必须含这些 id(公共 JS 靠它们操作,缺一个就半残)。"""
    src = read(os.path.join(ROOT, 'templates', '_placement_count_modal.html'))
    for el_id in ('placementCountModal', 'pcmTitle', 'pcmRecordName', 'pcmCurUnit',
                  'pcmCumUnit', 'pcmLoose', 'pcmLooseVal', 'pcmManual', 'pcmUnload',
                  'pcmUnloadWrap', 'pcmActHint', 'pcmImg', 'pcmMarks',
                  'mcmTitle', 'manualCountInput'):
        assert 'id="%s"' % el_id in src, f'共用弹框缺 id="{el_id}"'


@pytest.mark.parametrize('page', sorted(PAGES))
def test_page_renders_expected_dataset(page):
    """三页都要渲染服务端末算好的期望值 dataset(前端优先读它)。"""
    rel, _ = PAGES[page]
    src = read(os.path.join(ROOT, rel.replace('/', os.sep)))
    for attr in ('data-expected-zhi', 'data-has-zhi',
                 'data-expected-sanma', 'data-has-sanma'):
        assert attr in src, f'{page} 页的摆放图 block 没渲染 {attr}'


def test_shared_js_has_expect_helpers():
    """公共 JS 必须有「读服务端 dataset」与「兜底镜像」两个函数。"""
    src = read(JS)
    assert 'function readExpectedFromBlock' in src
    assert 'function computeExpectedZhi' in src
    assert 'COUNTABLE_UNITS' in src


def test_shared_js_syntax_ok():
    """node --check 必须过(公共模块三页都在用,语法错就是三页全挂)。"""
    node = shutil_which_node()
    if not node:
        pytest.skip('node 不可用')
    r = subprocess.run([node, '--check', JS], capture_output=True, text=True)
    assert r.returncode == 0, 'placement_count.js 语法错:\n' + r.stderr


def shutil_which_node():
    from shutil import which
    return which('node')


# ── 二 · 口径契约(前端 == 后端)────────────────────────────────────────

CASES = [
    # (备注, 数量, 原始单位)
    ('', '24', '支'),                       # 备注无支 → quantity 兜底
    ('', '24', 'y'),                        # y 不是可数单位 → 不兜底
    ('', '24', '桶'),                       # 桶可数 → 兜底
    ('', '24', '令'),                       # 令可数 → 兜底
    ('105支*32y+37y', '100', 'y'),           # 乘法项:支=105,散码=37(不是 69)
    ('50支+5y', '10', '支'),                 # 加法项
    ('12支', '3', '张'),                    # 有备注支数就不兜底
    ('0.5y', '2', '支'),                    # 小数散码 + 兜底
    ('30支', '5', '桶'),                    # 有备注支数
    ('2支*0.5y', '7', '支'),                # 小数乘法项
]


def test_frontend_expect_matches_backend():
    """前端 parseRemark + computeExpectedZhi 必须与 Python 后端逐案一致。

    后端口径:
      expected_zhi/has_zhi ← _helpers.compute_placement_expected_zhi
      expected_sanma/has_sanma ← _helpers.parse_loose_yards
    """
    from blueprints._helpers import compute_placement_expected_zhi, parse_loose_yards

    node = shutil_which_node()
    if not node:
        pytest.skip('node 不可用')

    payload = [{'remark': c[0], 'qty': c[1], 'unit': c[2]} for c in CASES]
    r = subprocess.run([node, PARITY_JS, json.dumps(payload)],
                       capture_output=True, text=True, encoding='utf-8')
    assert r.returncode == 0, 'node 口径对照脚本失败:\n' + r.stderr
    got = json.loads(r.stdout)

    assert len(got) == len(CASES)
    for (remark, qty, unit), g in zip(CASES, got):
        exp_zhi, has_zhi = compute_placement_expected_zhi(remark, qty, unit)
        exp_san, has_san = parse_loose_yards(remark)
        label = 'remark=%r qty=%r unit=%r' % (remark, qty, unit)
        assert bool(g['hasZhi']) == bool(has_zhi), \
            '%s → has_zhi 前端=%s 后端=%s' % (label, g['hasZhi'], has_zhi)
        assert abs(float(g['zhi']) - float(exp_zhi)) < 1e-6, \
            '%s → zhi 前端=%s 后端=%s' % (label, g['zhi'], exp_zhi)
        assert bool(g['hasSan']) == bool(has_san), \
            '%s → has_san 前端=%s 后端=%s' % (label, g['hasSan'], has_san)
        assert abs(float(g['san']) - float(exp_san)) < 1e-6, \
            '%s → san 前端=%s 后端=%s' % (label, g['san'], exp_san)


def test_backend_countable_units_match_js():
    """JS 的 COUNTABLE_UNITS 必须与后端 _COUNTABLE_UNITS 一致。"""
    from blueprints._helpers import _COUNTABLE_UNITS
    src = read(JS)
    m = re.search(r'var\s+COUNTABLE_UNITS\s*=\s*\[([^\]]*)\]', src)
    assert m, 'JS 里找不到 COUNTABLE_UNITS'
    js_units = set(re.findall(r"'([^']+)'", m.group(1)))
    assert js_units == set(_COUNTABLE_UNITS), \
        'JS=%s 后端=%s' % (sorted(js_units), sorted(_COUNTABLE_UNITS))
