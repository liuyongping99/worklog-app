# -*- coding: utf-8 -*-
"""一次性补丁：入库页「商品编号」独立成列，置于「商品名称」之前（2026-11-14）。

CRLF 模板用二进制等价的文本读写，每条替换都断言命中且只命中 1 次，
避免 Edit 跨行替换时静默吞掉相邻段落（2026-10-09 事故教训）。
执行：python -X utf8 tools/_patch_inbound_code_column.py
"""
import io
import os

ROOT = r'D:\WORKLOG-APP'


def crlf(s):
    return s.replace('\n', '\r\n')


def apply(rel_path, pairs):
    path = os.path.join(ROOT, rel_path)
    with io.open(path, 'r', encoding='utf-8', newline='') as f:
        text = f.read()
    for name, old, new in pairs:
        cnt = text.count(old)
        if cnt != 1:
            raise SystemExit('FAIL [%s] %s: matched %d times (expect 1)' % (rel_path, name, cnt))
        text = text.replace(old, new, 1)
    with io.open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    print('OK %-42s %d replacements' % (rel_path, len(pairs)))


# ────────────────────────────────────────────────────────────────
# 1) templates/inbound-records.html
# ────────────────────────────────────────────────────────────────
INBOUND = [
    ('CSS', crlf(r"""/* 2026-11-13:规格后显示商品编号 —— 编号放在 td 的 data-product-code 上,
   由 ::after 渲染成小徽章。用属性而不是内嵌 <span> 是因为全站有多处
   读 .spec-cell 的 textContent(校验/图片叠加/行内编辑),内嵌文本会被一起读走。*/
.inbound-page .record-table td.spec-cell[data-product-code]:not([data-product-code=""])::after {
    content: "编号 " attr(data-product-code);
    display: inline-block;
    margin-left: 0.4rem;
    padding: 0 0.35rem;
    background: #eef1ff;
    color: #5c6bc0;
    border: 1px solid #d5dbff;
    border-radius: 4px;
    font-size: 0.72rem;
    line-height: 1.5;
    white-space: nowrap;
    vertical-align: middle;
}
"""), crlf(r"""/* 2026-11-14:商品编号独立成列(在「商品名称」之前),不再挂在规格 cell 的 ::after 上。
   编号与规格分属两个 td,.spec-cell 的 textContent 依然只有规格本身,
   全站按 class 读规格的校验/图片叠加/行内编辑都不受影响。*/
.inbound-page .record-table .product-code-cell { font-size: 0.82rem; white-space: nowrap; }
.inbound-page .record-table .product-code-badge {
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
""")),

    ('thead', crlf(r"""                    <th style="width:35px;">序号</th>
                    <th class="eco-col" style="width:35px;">重点</th>
                    <th style="width:22%;">商品名称</th>
                    <th style="width:18%;">规格</th>
                    <th style="width:12%;">数量</th>
                    <th style="width:8%;">单位</th>
                    <th style="width:15%;">备注</th>
                    <th style="width:12%;">辅助单位提示</th>
                    <th style="width:240px;">操作</th>
"""), crlf(r"""                    <th style="width:35px;">序号</th>
                    <th class="eco-col" style="width:35px;">重点</th>
                    <th class="product-code-col" style="width:8%;">商品编号</th>
                    <th style="width:19%;">商品名称</th>
                    <th class="spec-cell" style="width:16%;">规格</th>
                    <th style="width:12%;">数量</th>
                    <th style="width:8%;">单位</th>
                    <th style="width:13%;">备注</th>
                    <th style="width:11%;">辅助单位提示</th>
                    <th style="width:240px;">操作</th>
""")),

    ('server-row', crlf(r"""                    <td class="product-name-cell" data-record-id-cell="{{ record.id }}" title="{{ record.product_name }}">{{ record.product_name }}</td>
                    {# 2026-11-13:商品编号挂在 td 的 data-product-code 上,CSS ::after 渲染在规格后 #}
                    <td class="spec-cell"{% if record.product_code %} data-product-code="{{ record.product_code }}"{% endif %}>{{ record.specification }}</td>
"""), crlf(r"""                    {# 2026-11-14:商品编号独立成列,置于「商品名称」之前;未匹配到编号显示 — #}
                    <td class="product-code-cell">{% if record.product_code %}<span class="product-code-badge">{{ record.product_code }}</span>{% else %}—{% endif %}</td>
                    <td class="product-name-cell" data-record-id-cell="{{ record.id }}" title="{{ record.product_name }}">{{ record.product_name }}</td>
                    <td class="spec-cell">{{ record.specification }}</td>
""")),

    ('search', crlf(r"""                var productNames = Array.from(g.querySelectorAll('.record-table td:nth-child(1)')).map(function(td) { return td.textContent; }).join(' ');
                var specs = Array.from(g.querySelectorAll('.record-table td:nth-child(2)')).map(function(td) { return td.textContent; }).join(' ');
                var match = !kw || supplier.toLowerCase().includes(kw) || productNames.toLowerCase().includes(kw) || specs.toLowerCase().includes(kw);
"""), crlf(r"""                // 2026-11-14:改按 class 取(原 nth-child(1)/(2) 实际读的是序号/重点列),
                //   并把新增的商品编号列一并纳入搜索。
                var productNames = Array.from(g.querySelectorAll('.record-table td.product-name-cell')).map(function(td) { return td.textContent; }).join(' ');
                var specs = Array.from(g.querySelectorAll('.record-table td.spec-cell')).map(function(td) { return td.textContent; }).join(' ');
                var codes = Array.from(g.querySelectorAll('.record-table td.product-code-cell')).map(function(td) { return td.textContent; }).join(' ');
                var match = !kw || supplier.toLowerCase().includes(kw) || productNames.toLowerCase().includes(kw) || specs.toLowerCase().includes(kw) || codes.toLowerCase().includes(kw);
""")),

    ('inline-save-1', crlf(r"""                        // tds[0] = 索引列: 保留行号, 只更新 mismatchIcon
                        tds[0].textContent = mismatchIcon(newMismatch) + (tds[0].lastChild ? tds[0].lastChild.textContent : '');
                        tds[2].textContent = r.product_name;
                        tds[3].textContent = r.specification;
                        // 2026-11-13:改品名/规格后重算商品编号(服务端回传),同步刷新「规格」后的编号
                        if (r.product_code) { tds[3].setAttribute('data-product-code', r.product_code); }
                        else { tds[3].removeAttribute('data-product-code'); }
                        tds[4].innerHTML = '<span class="qty-badge">' + escHtml(r.quantity) + '</span>';
                        tds[5].innerHTML = '<span class="unit-badge">' + escHtml(r.unit) + '</span>';
                        tds[6].textContent = r.remark || '-';
                        tds[6].className = 'remark-cell' + (r.remark ? ' has-content' : '');
                        var newPieceHint = getPieceHint(r.product_name, r.specification || '');
                        tds[7].innerHTML = (getInboundUnitHint(r.product_name, r.specification || '', r.quantity, r.unit, r.remark) || '—') + (newPieceHint ? '<br><span style="color:#0984e3;">' + escHtml(newPieceHint) + '</span>' : '');
"""), crlf(r"""                        // tds[0] = 索引列: 保留行号, 只更新 mismatchIcon
                        tds[0].textContent = mismatchIcon(newMismatch) + (tds[0].lastChild ? tds[0].lastChild.textContent : '');
                        // 2026-11-14:列序 [0]序号 [1]重点 [2]商品编号 [3]商品名称 [4]规格 [5]数量 [6]单位 [7]备注 [8]辅助提示 [9]操作
                        tds[2].innerHTML = productCodeInnerHtml(r.product_code);
                        tds[3].textContent = r.product_name;
                        tds[4].textContent = r.specification;
                        tds[5].innerHTML = '<span class="qty-badge">' + escHtml(r.quantity) + '</span>';
                        tds[6].innerHTML = '<span class="unit-badge">' + escHtml(r.unit) + '</span>';
                        tds[7].textContent = r.remark || '-';
                        tds[7].className = 'remark-cell' + (r.remark ? ' has-content' : '');
                        var newPieceHint = getPieceHint(r.product_name, r.specification || '');
                        tds[8].innerHTML = (getInboundUnitHint(r.product_name, r.specification || '', r.quantity, r.unit, r.remark) || '—') + (newPieceHint ? '<br><span style="color:#0984e3;">' + escHtml(newPieceHint) + '</span>' : '');
""")),

    ('inline-enter-1', crlf(r"""            // 进入编辑状态：把 td 内容替换为 input
            // 2026-08-15: tds[0]=索引,tds[1]=重点,跳过这两列;可编辑列从 tds[2] 起
            var vals = [
                tds[2].textContent.trim(),       // product_name
                tds[3].textContent.trim(),       // specification
                tds[4].textContent.trim(),       // quantity
                tds[5].textContent.trim(),       // unit
                tds[6].textContent.trim() === '-' ? '' : tds[6].textContent.trim()  // remark
            ];
            // 商品名称
            tds[2].innerHTML = '<input type="text" class="form-control form-control-sm edit-input" style="min-width:80px;" value="' + vals[0].replace(/"/g, '&quot;') + '">';
            // 规格
            // 2026-11-13:进编辑态先摘掉编号徽章(编辑框边上挂编号看不清),保存后按新规格回填
            tds[3].removeAttribute('data-product-code');
            tds[3].innerHTML = '<input type="text" class="form-control form-control-sm edit-input" style="min-width:60px;" value="' + vals[1].replace(/"/g, '&quot;') + '">';
            // 数量
            tds[4].innerHTML = '<input type="number" name="qty" class="form-control form-control-sm edit-input" style="width:100px;" value="' + vals[2] + '">';
            // 单位（下拉框）
            var unitOpts = ['支','kg','y','桶','张','件','箱','卷','块','令','斤'];
            var unitHtml = '<select class="form-control form-control-sm edit-input" style="width:70px;">';
            unitOpts.forEach(function(u) {
                unitHtml += '<option value="' + u + '"' + (u === vals[3] ? ' selected' : '') + '>' + u + '</option>';
            });
            unitHtml += '</select>';
            tds[5].innerHTML = unitHtml;
            // 备注
            tds[6].innerHTML = '<input type="text" name="remark" class="form-control form-control-sm edit-input" style="min-width:60px;" value="' + vals[4].replace(/"/g, '&quot;') + '" oninput="autoFillQtyFromRemark(this)">';
"""), crlf(r"""            // 进入编辑状态：把 td 内容替换为 input
            // 2026-11-14: tds[0]=索引, tds[1]=重点, tds[2]=商品编号(只读,不可编辑);可编辑列从 tds[3] 起
            var vals = [
                tds[3].textContent.trim(),       // product_name
                tds[4].textContent.trim(),       // specification
                tds[5].textContent.trim(),       // quantity
                tds[6].textContent.trim(),       // unit
                tds[7].textContent.trim() === '-' ? '' : tds[7].textContent.trim()  // remark
            ];
            // 商品名称
            tds[3].innerHTML = '<input type="text" class="form-control form-control-sm edit-input" style="min-width:80px;" value="' + vals[0].replace(/"/g, '&quot;') + '">';
            // 规格
            tds[4].innerHTML = '<input type="text" class="form-control form-control-sm edit-input" style="min-width:60px;" value="' + vals[1].replace(/"/g, '&quot;') + '">';
            // 数量
            tds[5].innerHTML = '<input type="number" name="qty" class="form-control form-control-sm edit-input" style="width:100px;" value="' + vals[2] + '">';
            // 单位（下拉框）
            var unitOpts = ['支','kg','y','桶','张','件','箱','卷','块','令','斤'];
            var unitHtml = '<select class="form-control form-control-sm edit-input" style="width:70px;">';
            unitOpts.forEach(function(u) {
                unitHtml += '<option value="' + u + '"' + (u === vals[3] ? ' selected' : '') + '>' + u + '</option>';
            });
            unitHtml += '</select>';
            tds[6].innerHTML = unitHtml;
            // 备注
            tds[7].innerHTML = '<input type="text" name="remark" class="form-control form-control-sm edit-input" style="min-width:60px;" value="' + vals[4].replace(/"/g, '&quot;') + '" oninput="autoFillQtyFromRemark(this)">';
""")),

    ('helper', crlf(r"""    // ── 构建入库明细行 ──
    function buildInboundRecordRow(rec, orderPk, tbody) {
"""), crlf(r"""    // ── 商品编号列(2026-11-14):服务端渲染 / JS 建行 / 行内编辑保存三处共用同一段 HTML ──
    function productCodeInnerHtml(code) {
        return code ? '<span class="product-code-badge">' + escHtml(code) + '</span>' : '—';
    }
    function productCodeCellHtml(code) {
        return '<td class="product-code-cell">' + productCodeInnerHtml(code) + '</td>';
    }

    // ── 构建入库明细行 ──
    function buildInboundRecordRow(rec, orderPk, tbody) {
""")),

    ('row-builder', crlf(r"""            '<td class="product-name product-name-cell" style="max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="' + escapedName + '">' + escHtml(rec.product_name) + '</td>' +
            // 2026-11-13:商品编号挂 data-product-code,CSS ::after 渲染在规格后(与服务端渲染一致)
            '<td class="spec spec-cell"' + (rec.product_code ? ' data-product-code="' + escAttr(rec.product_code) + '"' : '') + '>' + escHtml(rec.specification || '') + '</td>' +
"""), crlf(r"""            productCodeCellHtml(rec.product_code) +
            '<td class="product-name product-name-cell" style="max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="' + escapedName + '">' + escHtml(rec.product_name) + '</td>' +
            '<td class="spec spec-cell">' + escHtml(rec.specification || '') + '</td>' +
""")),

    ('inline-save-2', crlf(r"""                        // 2026-08-15: tds[0]=索引列,保留行号文本; 可编辑列从 tds[2] 起
                        tds[0].textContent = mismatchIcon(newMismatch) + (tds[0].lastChild ? tds[0].lastChild.textContent : '');
                        tds[2].textContent = r.product_name;
                        tds[2].title = r.product_name;
                        tds[3].textContent = r.specification || '';
                        // 2026-11-13:改品名/规格后重算商品编号(服务端回传),同步刷新「规格」后的编号
                        if (r.product_code) { tds[3].setAttribute('data-product-code', r.product_code); }
                        else { tds[3].removeAttribute('data-product-code'); }
                        tds[4].innerHTML = '<span class="qty-badge">' + escHtml(r.quantity) + '</span>';
                        tds[5].innerHTML = '<span class="unit-badge">' + escHtml(r.unit) + '</span>';
                        tds[6].textContent = r.remark || '-';
                        tds[6].className = 'remark-cell' + (r.remark ? ' has-content' : '');
                        var newPieceHint = getPieceHint(r.product_name, r.specification || '');
                        tds[7].innerHTML = (getInboundUnitHint(r.product_name, r.specification || '', r.quantity, r.unit, r.remark) || '—') + (newPieceHint ? '<br><span style="color:#0984e3;">' + escHtml(newPieceHint) + '</span>' : '');
"""), crlf(r"""                        // 2026-11-14: tds[0]=索引列;可编辑列从 tds[3] 起(tds[2] 是只读的商品编号)
                        tds[0].textContent = mismatchIcon(newMismatch) + (tds[0].lastChild ? tds[0].lastChild.textContent : '');
                        tds[2].innerHTML = productCodeInnerHtml(r.product_code);
                        tds[3].textContent = r.product_name;
                        tds[3].title = r.product_name;
                        tds[4].textContent = r.specification || '';
                        tds[5].innerHTML = '<span class="qty-badge">' + escHtml(r.quantity) + '</span>';
                        tds[6].innerHTML = '<span class="unit-badge">' + escHtml(r.unit) + '</span>';
                        tds[7].textContent = r.remark || '-';
                        tds[7].className = 'remark-cell' + (r.remark ? ' has-content' : '');
                        var newPieceHint = getPieceHint(r.product_name, r.specification || '');
                        tds[8].innerHTML = (getInboundUnitHint(r.product_name, r.specification || '', r.quantity, r.unit, r.remark) || '—') + (newPieceHint ? '<br><span style="color:#0984e3;">' + escHtml(newPieceHint) + '</span>' : '');
""")),

    ('inline-enter-2', crlf(r"""                // 进入编辑模式
                var vals = [
                    tds[2].textContent.trim(),       // product_name (2026-08-15: 跳过索引+重点列)
                    tds[3].textContent.trim(),
                    tds[4].textContent.trim(),
                    tds[5].textContent.trim(),
                    tds[6].textContent.trim() === '-' ? '' : tds[6].textContent.trim()
                ];
                // 2026-11-13:进编辑态先摘掉编号徽章(编辑框边上挂编号看不清),保存后按新规格回填
                tds[3].removeAttribute('data-product-code');
                tds[2].innerHTML = '<input type="text" class="form-control form-control-sm edit-input" style="min-width:80px;" value="' + escAttr(vals[0]) + '">';
                tds[3].innerHTML = '<input type="text" class="form-control form-control-sm edit-input" style="min-width:60px;" value="' + escAttr(vals[1]) + '">';
                tds[4].innerHTML = '<input type="number" name="qty" class="form-control form-control-sm edit-input" style="width:100px;" value="' + escAttr(vals[2]) + '">';
                var unitOpts = ['支','kg','y','桶','张','件','箱','卷','块','令','斤'];
                var unitHtml = '<select class="form-control form-control-sm edit-input" style="width:70px;">';
                unitOpts.forEach(function(u) { unitHtml += '<option value="' + u + '"' + (u === vals[3] ? ' selected' : '') + '>' + u + '</option>'; });
                unitHtml += '</select>';
                tds[5].innerHTML = unitHtml;
                tds[6].innerHTML = '<input type="text" name="remark" class="form-control form-control-sm edit-input" style="min-width:60px;" value="' + escAttr(vals[4]) + '" oninput="autoFillQtyFromRemark(this)">';
"""), crlf(r"""                // 进入编辑模式 (2026-11-14: tds[2] 商品编号只读,可编辑列从 tds[3] 起)
                var vals = [
                    tds[3].textContent.trim(),       // product_name
                    tds[4].textContent.trim(),
                    tds[5].textContent.trim(),
                    tds[6].textContent.trim(),
                    tds[7].textContent.trim() === '-' ? '' : tds[7].textContent.trim()
                ];
                tds[3].innerHTML = '<input type="text" class="form-control form-control-sm edit-input" style="min-width:80px;" value="' + escAttr(vals[0]) + '">';
                tds[4].innerHTML = '<input type="text" class="form-control form-control-sm edit-input" style="min-width:60px;" value="' + escAttr(vals[1]) + '">';
                tds[5].innerHTML = '<input type="number" name="qty" class="form-control form-control-sm edit-input" style="width:100px;" value="' + escAttr(vals[2]) + '">';
                var unitOpts = ['支','kg','y','桶','张','件','箱','卷','块','令','斤'];
                var unitHtml = '<select class="form-control form-control-sm edit-input" style="width:70px;">';
                unitOpts.forEach(function(u) { unitHtml += '<option value="' + u + '"' + (u === vals[3] ? ' selected' : '') + '>' + u + '</option>'; });
                unitHtml += '</select>';
                tds[6].innerHTML = unitHtml;
                tds[7].innerHTML = '<input type="text" name="remark" class="form-control form-control-sm edit-input" style="min-width:60px;" value="' + escAttr(vals[4]) + '" oninput="autoFillQtyFromRemark(this)">';
""")),
]


# ────────────────────────────────────────────────────────────────
# 2) templates/_smart_add_modal.html (三页共用,按目标表头自适应列数)
# ────────────────────────────────────────────────────────────────
SMART_ADD = [
    ('row-builder', crlf(r"""    tr.innerHTML =
        // 1. 序号(可能带 ❌/💡/❌ 前缀图标)
        '<td style="text-align:center;color:#868e96;font-size:0.85rem;">'+prefix+(tbody.children.length+1)+'</td>' +
        // 2. 重点(eco-col)— 永远占位,服务端按 has_eco 控制 .no-eco class 隐藏整列
        '<td class="eco-col"></td>' +
        // 3. 商品名称
        '<td class="product-name-cell" style="font-size:0.9rem;">'+escHtml(rec.product_name)+'</td>' +
        // 4. 规格
        // 2026-11-13:商品编号(入库页批量解析走的也是本函数)—— 编号挂在 data 属性上,
        //   由入库页 CSS ::after 渲染在规格后;出货/装柜没有该字段,属性不会出现。
        '<td class="spec-cell" style="color:#636e72;font-size:0.9rem;"'
            + (rec.product_code ? ' data-product-code="'+escAttr(rec.product_code)+'"' : '') + '>'
            + escHtml(rec.specification||'')+'</td>' +
"""), crlf(r"""    // 2026-11-14:入库页把商品编号独立成列(在商品名称之前)。本函数三页共用,
    //   按目标表格表头是否带 th.product-code-col 决定是否补 td,出货/装柜不受影响。
    var _codeTd = '';
    var _tbl = tbody && tbody.closest ? tbody.closest('table.record-table') : null;
    if (_tbl && _tbl.querySelector('thead th.product-code-col')) {
        _codeTd = '<td class="product-code-cell">'
            + (rec.product_code ? '<span class="product-code-badge">'+escHtml(rec.product_code)+'</span>' : '—')
            + '</td>';
    }
    tr.innerHTML =
        // 1. 序号(可能带 ❌/💡/❌ 前缀图标)
        '<td style="text-align:center;color:#868e96;font-size:0.85rem;">'+prefix+(tbody.children.length+1)+'</td>' +
        // 2. 重点(eco-col)— 永远占位,服务端按 has_eco 控制 .no-eco class 隐藏整列
        '<td class="eco-col"></td>' +
        _codeTd +
        // 3. 商品名称
        '<td class="product-name-cell" style="font-size:0.9rem;">'+escHtml(rec.product_name)+'</td>' +
        // 4. 规格(编号已独立成列,规格 cell 文本保持干净)
        '<td class="spec-cell" style="color:#636e72;font-size:0.9rem;">'
            + escHtml(rec.specification||'')+'</td>' +
""")),
]


# ────────────────────────────────────────────────────────────────
# 3) templates/_record_image_script.html (AI 比对列表头定位)
# ────────────────────────────────────────────────────────────────
IMAGE_SCRIPT = [
    ('match-col-th', crlf(r"""    // 表头宽容:smart-add modal 可能没有 spec-cell class,fallback th:nth-child(4)
    var specTh = theadRow && theadRow.querySelector('th.spec-cell, th:nth-child(4)');
"""), crlf(r"""    // 表头宽容:优先按 class 找规格 th(入库页规格已不是第 4 列),找不到再 fallback th:nth-child(4)
    // 注意:不能用逗号选择器 —— querySelector 按 DOM 顺序返回首个匹配,会把第 4 个 th 当成规格。
    var specTh = theadRow && (theadRow.querySelector('th.spec-cell') || theadRow.querySelector('th:nth-child(4)'));
""")),
]


if __name__ == '__main__':
    apply(r'templates\inbound-records.html', INBOUND)
    apply(r'templates\_smart_add_modal.html', SMART_ADD)
    apply(r'templates\_record_image_script.html', IMAGE_SCRIPT)
    print('DONE: all replacements verified (each matched exactly once)')
