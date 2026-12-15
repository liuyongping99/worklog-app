# -*- coding: utf-8 -*-
"""OCR golden set 门禁（2026-12-15）。

数据来源：`tests/ocr_golden_set.json`（由 `scratchtools/_sync_ocr_golden_set.py`
从 `/ocr-review` 人工结论里的「识别错误-纳入」样本生成；「业务放行-排除」永不进）。

三条设计契约：
  1. **只锁结果，不锁路径**：断言只看 OCR 输出里能不能匹配 `expect` 正则；
     不 assert `ocr_preprocess_kind` / 走了哪几遍 pass。换算法、加 pass、改路由
     都可以，只要这些曾出错的样本结果不退化。
  2. **图片固化**：19 张图已复制到 `tests/fixtures/ocr_golden_set/`，不依赖
     `upload/`，避免历史断链（worktree 清理误删）让门禁静默失效。
  3. **pending 用 xfail(strict=True)**：当前仍读不对的样本不算门禁失败，但一旦
     被修好会变成 XPASS→失败，提醒把 status 升为 gate（不让人白白修好却
     忘记进门禁）。

跑法：`python -X utf8 -m pytest tests/test_ocr_golden_set.py -q`
一键入口：`python -X utf8 scratchtools/_run_ocr_gate.py`
"""
import json
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, 'tests', 'ocr_golden_set.json')


def _load_manifest():
    with open(MANIFEST, encoding='utf-8') as f:
        return json.load(f)


_MANIFEST = _load_manifest()
_CASES = _MANIFEST['cases']


def _params():
    params = []
    for c in _CASES:
        labels = '+'.join(e['label'] for e in c['expect'])
        cid = f"#{c['event_id']}-{c['product_name']}-{labels}"
        if c['status'] == 'gate':
            params.append(pytest.param(c, id=cid))
        else:
            params.append(pytest.param(
                c, id=cid,
                marks=pytest.mark.xfail(strict=True,
                                        reason=c.get('miss_note') or '待修')))
    return params


def test_manifest_integrity():
    """清单自检（不跑 OCR，秒级）：来源、状态、期望、固件路径都在。"""
    assert _CASES, 'golden set 为空'
    valid = {'gate', 'pending'}
    seen = set()
    for c in _CASES:
        eid = c['event_id']
        assert eid not in seen, f'event_id 重复: {eid}'
        seen.add(eid)
        assert c['status'] in valid, f'#{eid} status 非法: {c["status"]}'
        assert c['expect'], f'#{eid} 缺 expect'
        for e in c['expect']:
            assert e.get('label') and e.get('regex'), f'#{eid} expect 不完整'
            re.compile(e['regex'])  # 正则必须合法
        assert os.path.exists(os.path.join(ROOT, c['fixture'])), \
            f'#{eid} fixture 缺失: {c["fixture"]}'
        assert c['product_name'], f'#{eid} 缺品名（无法复现退化路由）'
    meta = _MANIFEST['meta']
    assert meta['gate_count'] == sum(1 for c in _CASES if c['status'] == 'gate')
    assert meta['pending_count'] == sum(1 for c in _CASES if c['status'] == 'pending')


@pytest.mark.parametrize('case', _params())
def test_ocr_golden_set(case):
    """门禁主体：按生产同款调用跑 OCR，只校验期望字段是否读得出。"""
    from blueprints.ocr_engine import get_ocr_engine, ocr_preprocess_kind

    img = os.path.join(ROOT, case['fixture'])
    pn = case['product_name']
    with open(img, 'rb') as f:
        data = f.read()

    # 与 blueprints/ocr_pipeline.py:184 生产调用链同构：
    # 由品名实时决定 kind（不写死，改路由也随生产一起变），再走 extract_text_with_conf。
    kind = ocr_preprocess_kind(pn)
    engine = get_ocr_engine('paddleocr')
    text, _conf = engine.extract_text_with_conf(
        data, preprocess_kind=kind, product_name=pn)
    text = text or ''

    missing = [e['label'] for e in case['expect']
               if not re.search(e['regex'], text)]
    assert not missing, (
        f"#{case['event_id']} {pn}（{case['specification']}）"
        f" 期望未命中: {missing}；kind={kind}；OCR 输出={text!r}"
    )
