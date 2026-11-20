# -*- coding: utf-8 -*-
"""2026-11-14: shipping-records 商品明细区新增「商品编号」列(在商品名称之前)。

未匹配编号显示红色「未匹配」(入库页是「—」)。
按 SOP:每条替换断言唯一命中 + 全量预检后再写 + 保持各文件原有换行符。
涉及 CRLF 文件:shipping.py / shipping-records.html / _smart_add_modal.html /
test_shipping_row_cell_count.py;新建的测试文件末尾统一转 CRLF。
"""
import os
import sys

ROOT = r'D:/WORKLOG-APP'

# ---------------------------------------------------------------- blueprints
SHIPPING_PY = [
    ('import Product',
     """    DailyOrderCheck,  # 2026-10-26: 日终盘点(手填当日单据总量)
)""",
     """    DailyOrderCheck,  # 2026-10-26: 日终盘点(手填当日单据总量)
    Product,  # 2026-11-14: 明细行回填商品编号
)"""),

    ('page render lookup + per-row code',
     """    for group in groups:
        for item in group['records']:
            # 2026-09-29: 皮革/木板类不显示行级图片按钮 —— 模板守卫 `{% if not item.is_board %}`""",
     """    # 2026-11-14:明细行回填商品编号 —— 商品名+规格命中 product 表的 product_code,
    #   与入库页同一口径。一次查表 + 内存匹配(不逐行查库)。
    code_lookup = Product.get_code_lookup()
    for group in groups:
        for item in group['records']:
            item['product_code'] = Product.match_code(
                item.get('product_name', ''), item.get('specification', ''), code_lookup)
            # 2026-09-29: 皮革/木板类不显示行级图片按钮 —— 模板守卫 `{% if not item.is_board %}`"""),

    ('batch response product_code',
     """    records = result['records']
    skipped = result['skipped']""",
     """    records = result['records']
    skipped = result['skipped']
    # 2026-11-14:回传商品编号供前端新建行显示(一次查表,批量共用同一份快照)
    code_lookup = Product.get_code_lookup()
    for rec in records:
        rec['product_code'] = Product.match_code(
            rec.get('product_name', ''), rec.get('specification', ''), code_lookup)"""),

    ('PUT response recompute product_code',
     """    ShippingRecord.update(record_id, data)
    updated = ShippingRecord.get_by_id(record_id)
    AuditLog.log('update_record', 'shipping_order', updated['order_pk'], detail={'record_id': record_id})""",
     """    ShippingRecord.update(record_id, data)
    updated = ShippingRecord.get_by_id(record_id)
    # 2026-11-14:改品名/规格后商品编号要重算 —— 前端行内编辑保存后刷新编号列
    updated['product_code'] = Product.match_code(
        updated.get('product_name', ''), updated.get('specification', ''))
    AuditLog.log('update_record', 'shipping_order', updated['order_pk'], detail={'record_id': record_id})"""),
]

# ------------------------------------------------------------------ templates
SHIPPING_HTML = [
    ('CSS: badge + red missing',
     """.shipping-page .record-table .match-col { text-align: center; padding: 0.25rem; }""",
     """.shipping-page .record-table .match-col { text-align: center; padding: 0.25rem; }
/* 2026-11-14:商品编号独立成列(在「商品名称」之前)。编号与规格分属两个 td,
   .spec-cell 的 textContent 保持干净;未匹配显示红色「未匹配」。*/
.shipping-page .record-table .product-code-cell { font-size: 0.82rem; white-space: nowrap; }
.shipping-page .record-table .product-code-badge {
    display: inline-block;
    padding: 0 0.35rem;
    background: #eef1ff;
    color: #5c6bc0;
    border: 1px solid #d5dbff;
    border-radius: 4px;
    font-size: 0.72rem;
    line-height: 1.5;
    white-space: nowrap;
}
.shipping-page .record-table .product-code-missing {
    color: #d63031;
    font-size: 0.78rem;
    font-weight: 600;
    white-space: nowrap;
}"""),

    ('thead: 9 -> 10 columns',
     """                        <th style="width:35px;">序号</th>
                        <th class="eco-col" style="width:35px;">重点</th>
                        <th style="width:22%;">商品名称</th>
                        <th style="width:18%;">规格</th>
                        <th style="width:12%;">数量</th>
                        <th style="width:8%;">单位</th>
                        <th style="width:15%;">备注</th>
                        <th style="width:12%;">辅助单位提示</th>""",
     """                        <th style="width:35px;">序号</th>
                        <th class="eco-col" style="width:35px;">重点</th>
                        {# 2026-11-14:商品编号独立成列,置于「商品名称」之前;未匹配显示红色「未匹配」 #}
                        <th class="product-code-col" style="width:8%;">商品编号</th>
                        <th style="width:19%;">商品名称</th>
                        <th class="spec-cell" style="width:16%;">规格</th>
                        <th style="width:12%;">数量</th>
                        <th style="width:8%;">单位</th>
                        <th style="width:13%;">备注</th>
                        <th style="width:11%;">辅助单位提示</th>"""),

    ('server row: code td before name td',
     """                    <td class="product-name-cell" style="font-size:0.9rem;" data-record-id-cell="{{ item.id }}">{{ item.product_name }}</td>""",
     """                    <td class="product-code-cell">{% if item.product_code %}<span class="product-code-badge">{{ item.product_code }}</span>{% else %}<span class="product-code-missing" title="商品档案中未找到匹配的编号">未匹配</span>{% endif %}</td>
                    <td class="product-name-cell" style="font-size:0.9rem;" data-record-id-cell="{{ item.id }}">{{ item.product_name }}</td>"""),

    ('search includes code column',
     """            var specs = Array.from(g.querySelectorAll('.record-table td.spec-cell')).map(function(td) { return td.textContent; }).join(' ');
            var match = !kw || customer.toLowerCase().includes(kw) || productNames.toLowerCase().includes(kw) || specs.toLowerCase().includes(kw);""",
     """            var specs = Array.from(g.querySelectorAll('.record-table td.spec-cell')).map(function(td) { return td.textContent; }).join(' ');
            var codes = Array.from(g.querySelectorAll('.record-table td.product-code-cell')).map(function(td) { return td.textContent; }).join(' ');
            var match = !kw || customer.toLowerCase().includes(kw) || productNames.toLowerCase().includes(kw) || specs.toLowerCase().includes(kw) || codes.toLowerCase().includes(kw);"""),

    ('script: helper + window hook',
     """<script>
    // ── 行级 OCR 匹配徽章（任务流 OCR-Match 前端） ──""",
     """<script>
    // 2026-11-14:商品编号列 —— 未匹配显示红色「未匹配」(入库页是「—」,差异只在本页)。
    // 共享弹窗 buildShippingRecordRow 通过 window.productCodeMissingHtml 取未匹配占位,
    // 未定义该钩子的页面(入库)自动回退「—」,装柜页无编号列。
    function productCodeInnerHtml(code) {
        return code ? '<span class="product-code-badge">' + escHtml(code) + '</span>'
                    : '<span class="product-code-missing" title="商品档案中未找到匹配的编号">未匹配</span>';
    }
    window.productCodeMissingHtml = function() {
        return productCodeInnerHtml('');
    };
    // ── 行级 OCR 匹配徽章（任务流 OCR-Match 前端） ──"""),

    ('inline edit save refreshes code cell',
     """                        var _oldBadgeHtml = tr.dataset.matchBadgeHtml || '';
                        if (nameTd) {""",
     """                        var _oldBadgeHtml = tr.dataset.matchBadgeHtml || '';
                        // 2026-11-14:改品名/规格后按服务端回传值刷新编号列(未匹配转红色)
                        var codeTd = tr.querySelector('.product-code-cell');
                        if (codeTd) codeTd.innerHTML = productCodeInnerHtml(r.product_code);
                        if (nameTd) {"""),
]

# ------------------------------------------------------------- shared modal
SMART_ADD = [
    ('missing-code placeholder via page hook',
     """    // 2026-11-14:入库页把商品编号独立成列(在商品名称之前)。本函数三页共用,
    //   按目标表格表头是否带 th.product-code-col 决定是否补 td,出货/装柜不受影响。
    var _codeTd = '';
    var _tbl = tbody && tbody.closest ? tbody.closest('table.record-table') : null;
    if (_tbl && _tbl.querySelector('thead th.product-code-col')) {
        _codeTd = '<td class="product-code-cell">'
            + (rec.product_code ? '<span class="product-code-badge">'+escHtml(rec.product_code)+'</span>' : '—')
            + '</td>';
    }""",
     """    // 2026-11-14:入库 + 出货页把商品编号独立成列(在商品名称之前)。本函数三页共用,
    //   按目标表格表头是否带 th.product-code-col 决定是否补 td,装柜页不受影响。
    //   未匹配占位由页面级钩子决定:出货页是红色「未匹配」,入库页回退「—」。
    var _codeTd = '';
    var _tbl = tbody && tbody.closest ? tbody.closest('table.record-table') : null;
    if (_tbl && _tbl.querySelector('thead th.product-code-col')) {
        var _missing = (typeof window.productCodeMissingHtml === 'function')
            ? window.productCodeMissingHtml() : '—';
        _codeTd = '<td class="product-code-cell">'
            + (rec.product_code ? '<span class="product-code-badge">'+escHtml(rec.product_code)+'</span>' : _missing)
            + '</td>';
    }"""),
]

# ------------------------------------------------------------------- tests
ROW_COUNT_TEST = [
    ('expected columns 9 -> 10',
     """# 服务端模板表头列数(shipping-records.html:712-720 9 个 <th>)。
# buildShippingRecordRow 生成的 td 数必须等于此值,否则列错位。
EXPECTED_HEADER_COLUMNS = 9""",
     """# 服务端模板表头列数(shipping-records.html 10 个 <th>,2026-11-14 加商品编号列)。
# buildShippingRecordRow 生成的 td 数必须等于此值,否则列错位。
EXPECTED_HEADER_COLUMNS = 10"""),

    ('jsdom shell thead',
     """    '<th>序号</th>' +
    '<th class="eco-col">重点</th>' +
    '<th>商品名称</th>' +
    '<th class="spec-cell">规格</th>' +""",
     """    '<th>序号</th>' +
    '<th class="eco-col">重点</th>' +
    '<th class="product-code-col">商品编号</th>' +
    '<th>商品名称</th>' +
    '<th class="spec-cell">规格</th>' +"""),

    ('class docstring',
     """class TestShippingRowCellCount:
    \"\"\"AI→添加新建行 cell 数应等于 server 表头列数(9)。\"\"\"""",
     """class TestShippingRowCellCount:
    \"\"\"AI→添加新建行 cell 数应等于 server 表头列数(10)。\"\"\""""),

    ('method docstring',
     """        \"\"\"buildShippingRecordRow 应生成 9 个 td,与 server 表头 9 列对齐。

        修复前(2026-08-22 前):硬塞 match-col → 10 cells → 数量及之后列错位。
        修复后:_ensureMatchColumn 按需补建,新建行初始 9 cells。
        \"\"\"""",
     """        \"\"\"buildShippingRecordRow 应生成 10 个 td,与 server 表头 10 列对齐。

        修复前(2026-08-22 前):硬塞 match-col → 10 cells vs 当时 9 列表头 → 错位。
        修复后:_ensureMatchColumn 按需补建;2026-11-14 表头加编号列后新建行 10 cells。
        \"\"\""""),

    ('dataRow gains code td',
     """            dataRow.innerHTML = '<td class="seq-cell"></td><td class="eco-col"></td>' +
                '<td class="product-name-cell">PVC桌布</td><td class="spec-cell">1.2x1.8m</td>' +""",
     """            dataRow.innerHTML = '<td class="seq-cell"></td><td class="eco-col"></td>' +
                '<td class="product-code-cell">—</td>' +
                '<td class="product-name-cell">PVC桌布</td><td class="spec-cell">1.2x1.8m</td>' +"""),

    ('warn row colspan',
     """            warnRow.innerHTML = '<td colspan="9">⚠ 警告</td>';""",
     """            warnRow.innerHTML = '<td colspan="10">⚠ 警告</td>';"""),

    ('assert message',
     """            f'(9 + match-col = 10)'""",
     """            f'(10 + match-col = 11)'"""),
]

PATCHES = [
    ('blueprints/shipping.py', SHIPPING_PY),
    ('templates/shipping-records.html', SHIPPING_HTML),
    ('templates/_smart_add_modal.html', SMART_ADD),
    ('tests/test_shipping_row_cell_count.py', ROW_COUNT_TEST),
]


def load(path):
    with open(path, 'rb') as f:
        raw = f.read()
    nl = '\r\n' if b'\r\n' in raw else '\n'
    return raw.decode('utf-8').replace('\r\n', '\n'), nl


def main():
    # Phase 1: validate every anchor on every file BEFORE writing anything.
    loaded = {}
    print('=== phase 1: anchor pre-check ===')
    for rel, pairs in PATCHES:
        path = os.path.join(ROOT, rel)
        text, nl = load(path)
        loaded[rel] = [text, nl]
        for label, old, new in pairs:
            n = text.count(old)
            if n != 1:
                print('ABORT %s / %s -> %d hits (want 1)' % (rel, label, n))
                sys.exit(1)
            if old == new:
                print('ABORT %s / %s -> identical old/new' % (rel, label))
                sys.exit(1)
        print('  OK  %-46s %d anchors | nl=%s' % (rel, len(pairs), repr(nl)))

    # Phase 2: apply + write back with original line endings.
    print('=== phase 2: apply ===')
    for rel, pairs in PATCHES:
        text, nl = loaded[rel]
        for label, old, new in pairs:
            text = text.replace(old, new, 1)
        payload = text.replace('\n', nl).encode('utf-8')
        with open(os.path.join(ROOT, rel), 'wb') as f:
            f.write(payload)
        crlf = payload.count(b'\r\n')
        lf = payload.count(b'\n')
        bad = (lf - crlf) if nl == '\r\n' else crlf
        print('  OK  %-46s %d replacements | line-ending mismatches=%d'
              % (rel, len(pairs), bad))

    # Phase 3: keep the newly created test file on CRLF like the rest of tests/.
    new_test = os.path.join(ROOT, 'tests', 'test_shipping_product_code.py')
    if os.path.exists(new_test):
        text, nl = load(new_test)
        payload = text.replace('\n', '\r\n').encode('utf-8')
        with open(new_test, 'wb') as f:
            f.write(payload)
        print('  OK  tests/test_shipping_product_code.py -> CRLF')
    print('DONE')


if __name__ == '__main__':
    main()
