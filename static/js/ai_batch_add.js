/**
 * 三页 JS 共享第 3 块：入库 / 装柜 AI 批量添加组
 *
 * 抽出前：inbound-records.html 与 loading-orders.html 各有一份逐字同构的
 *   syncVerifiedBadge / submitAiResults / buildRecordInfoMap / findRecordInfoById
 *   （函数体相似度 0.97+），且两页都在覆盖 _smart_add_modal.html 的共享 submitAiResults。
 * 抽出后：逻辑只有这一份；页面差异由 window.AI_BATCH_CFG 注入。
 *
 * 依赖（全部来自 _smart_add_modal.html 的全局 var / function）：
 *   _smartAddApi / _smartFillOrderPk / _smartFillOrderId / _smartAiImageFile
 *   showLoading / hideLoading / closeSmartFill / updateOrderDocNumber / insertAiImage
 *   pageToast / notifyImportValidation
 *
 * 加载顺序：必须在 _smart_add_modal.html 与页面主 script 之后（才能覆盖共享 submitAiResults）。
 * 配置读取为惰性（调用时读 window.AI_BATCH_CFG），兼容装柜页在 DOMContentLoaded 内注入配置。
 */
(function () {
    'use strict';

    function cfg() {
        return window.AI_BATCH_CFG || {};
    }

    // ── 「✓ 已核查」只读徽章 —— 与服务端渲染保持一致 ──────────────────
    // 服务端模板给已核查行渲染 <span class="status-badge verified-badge lock-show">✓ 已核查</span>。
    // lock-show 语义:锁定时可见(只读状态标识),解锁时隐藏(改由 JS 的 ✅ toggle 承担交互)。
    // 本函数补齐"本次会话内才核查"的行 —— 它们在首屏 DOM 里没有这个元素。
    // 挂 window:装柜页 script 整体在 DOMContentLoaded 回调里,普通 function 声明出不来全局。
    window.syncVerifiedBadge = function(tr, verified) {
        if (!tr) return;
        var opCell = tr.querySelector('td.actions-cell');
        if (!opCell) return;
        var existing = opCell.querySelector('.verified-badge');
        if (!verified) {
            if (existing) existing.remove();
            return;
        }
        if (existing) return;   // 已有(服务端渲染的)则不重复加
        var badge = document.createElement('span');
        badge.className = 'status-badge verified-badge lock-show';
        badge.title = '该行已核查';
        badge.textContent = '✓ 已核查';
        // 插在「✓ 点数」徽章之前,和模板的渲染顺序一致
        var placementBadge = opCell.querySelector('.placement-badge');
        if (placementBadge) opCell.insertBefore(badge, placementBadge);
        else opCell.appendChild(badge);
    };

    // ── 覆盖共享 _smart_add_modal.html 的 submitAiResults ──
    // 原因：共享模板发送 {items} 但入库/装柜 API 需要 {records}；行格式也需匹配各自页面。
    window.submitAiResults = function() {
        if (window._smartFillOrderPk === null) { pageToast('缺少订单信息', 'warn'); return; }
        var rows = document.querySelectorAll('#aiResultBody tr'), items = [], i, row, pn, sp, qt, un, rm;
        for (i = 0; i < rows.length; i++) {
            row = rows[i];
            pn = row.querySelector('[data-field="product_name"]').value.trim();
            sp = row.querySelector('[data-field="specification"]').value.trim();
        qt = row.querySelector('[data-field="quantity"]').value.trim();
        un = typeof _normalizeAiUnit === 'function'
            ? _normalizeAiUnit(row.querySelector('[data-field="unit"]').value)
            : row.querySelector('[data-field="unit"]').value;
        rm = row.querySelector('[data-field="remark"]').value.trim();
            if (pn && qt) items.push({product_name:pn, specification:sp, quantity:qt, unit:un, remark:rm});
        }
        if (items.length === 0) { pageToast('没有有效的数据可添加', 'warn'); return; }

        var doBatchAdd = function(imgData) {
            if (typeof showLoading === 'function') showLoading('批量添加中...');
            fetch(window._smartAddApi + '/' + window._smartFillOrderPk + '/records/batch', {
                method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({records: items})
            }).then(function(r){return r.json();}).then(function(data){
                if (typeof hideLoading === 'function') hideLoading();
                if (data.success) {
                    updateOrderDocNumber(); closeSmartFill();
                    if (data.records && data.records.length > 0) {
                        var groupAttr = cfg().groupAttr || 'data-order-id';
                        var dateGroup = document.querySelector('.date-group[' + groupAttr + '="' + window._smartFillOrderId + '"]');
                        var tbody = dateGroup ? dateGroup.querySelector('.record-table tbody') : null;
                        if (tbody) {
                            data.records.forEach(function(item){
                                var tr = cfg().buildRow(item, window._smartFillOrderId, tbody);
                                tbody.appendChild(tr);
                            });
                            if (typeof cfg().bindAfterAdd === 'function') cfg().bindAfterAdd();
                            cfg().recalcSummary(dateGroup);
                            if (imgData && imgData.success && imgData.image) insertAiImage(imgData, dateGroup);
                            if (typeof notifyImportValidation === 'function') notifyImportValidation(data.validation);
                        }
                    }
                } else { pageToast('添加失败：' + (data.error || '未知错误'), 'error'); }
            }).catch(function(err){ pageToast('请求失败：'+err, 'error'); });
        };

        if (window._smartAiImageFile) {
            if (typeof showLoading === 'function') showLoading('上传图片中...');
            var fd = new FormData(); fd.append('image', window._smartAiImageFile); fd.append('source', 'ai');
            fetch(window._smartAddApi + '/' + window._smartFillOrderPk + '/images', { method:'POST', body:fd })
            .then(function(r){return r.json();}).then(function(d){doBatchAdd(d);}).catch(function(){doBatchAdd(null);});
        } else { doBatchAdd(null); }
    };

    // ── Record 图片辅助函数 ──
    window.buildRecordInfoMap = function() {
        var map = {};
        var selector = cfg().recordInfoSelector || '.record-table tr[data-record-id]';
        document.querySelectorAll(selector).forEach(function(tr) {
            var id = tr.getAttribute('data-record-id');
            var nameEl = tr.querySelector('.product-name-cell');
            var specEl = tr.querySelector('.spec-cell');
            if (id && nameEl) {
                map[id] = { record_pk: id, product_name: nameEl.textContent.trim(), specification: specEl ? specEl.textContent.trim() : '' };
            }
        });
        return map;
    };
    window.findRecordInfoById = function(recordId) {
        // 入库页原本会把映射写回 window._recordInfoMap,装柜页只做惰性读取不写回。
        // 配置 cacheRecordInfo 保留这个差异（外部若手工改过缓存，两页行为仍与抽出前一致）。
        if (cfg().cacheRecordInfo) {
            window._recordInfoMap = window._recordInfoMap || window.buildRecordInfoMap();
            return window._recordInfoMap[recordId];
        }
        return (window._recordInfoMap || window.buildRecordInfoMap())[recordId];
    };
})();
