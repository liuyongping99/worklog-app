// ============================================================
// Order note modal (shared by shipping / inbound / loading)
// ============================================================
// 订单备注弹框共享实现 —— 2026-12-17 从三页模板逐字抽出。
// 三页业务语义一致（过账态只改备注 / 未过账可改客户与日期），
// 差异全部由 window.RECORD_NOTE_CFG 配置注入，行为零变化。
//
// 配置契约（页面在引入本文件【之前】设好 window.RECORD_NOTE_CFG）：
//   apiBase          '订单 API 前缀'，如 '/api/v1/shipping-orders'
//   groupAttr        'date-group 主键属性名'：'data-order-id'(出货/入库) | 'data-order-pk'(装柜)
//   postedAttr       '过账标记属性名'：'data-posted'
//   dateEnabled      是否有日期输入框：true(出货/入库) | false(装柜)
//   dateLabel        日期为空提示文案：'出货日期' | '入库日期'
//   dateRowPrefix    updateDateRow 写回 .group-date 的前缀：'📅 '(出货) | ''(入库)
//   customerLabel    客户为空提示文案：'客户' | '供应商'
//   customerRequired 客户是否必填：true(出货/入库) | false(装柜，空则不发该字段)
//   dateRequired     日期是否必填：true(出货/入库) | false(装柜无日期)
//   customerPayload  PATCH 客户字段名：'customer'(出货/装柜) | 'supplier'(入库)
//   customerResponse 响应客户字段名：'customer'(出货/装柜) | 'supplier'(入库)
//   customerSelector 局部更新客户元素选择器：'.group-customer' | '.group-supplier'
//   customerCreate   客户 span 不存在时是否创建：false(出货/入库) | true(装柜)
//   numSelector      单号元素选择器：'.group-num'(出货/入库) | '.order-num'(装柜)
//   numPrefix/numSuffix  单号文本包装：'第'+n+'单'(出货) | '#'+n(入库) | '订单 #'+n(装柜)
//   bindNoteButtons  是否由本模块绑定 .note-btn 点击：true(入库/装柜) | false(出货，页面自己绑)
//
// 依赖（来自 common.js）：pageToast
// 暴露到 window 的全局函数（模板 onclick / 页面脚本会调用）：
//   openNoteModal / closeNoteModal / clearNote / saveNote
//   updateNoteRow / updateNoteBtn / updateCustomerRow / updateDateRow / updateOrderNumRow
//   bindNoteButtons（仅当 cfg.bindNoteButtons=true 时自动调用）
// ============================================================

(function (global) {
    'use strict';

    var cfg = global.RECORD_NOTE_CFG;
    if (!cfg) {
        if (global.console) console.error('[record_note_modal] window.RECORD_NOTE_CFG 未设置，备注弹框未初始化');
        return;
    }

    var currentNoteOrderPk = null;
    var currentNotePosted = false;

    function $el(id) { return document.getElementById(id); }

    function groupOf(orderPk) {
        return document.querySelector('.date-group[' + cfg.groupAttr + '="' + orderPk + '"]');
    }

    function openNoteModal(orderPk, orderDate, orderCustomer, currentNote) {
        currentNoteOrderPk = orderPk;
        // 过账态:只允许改订单备注 —— 日期/客户禁掉(它们进账,改要红字冲销)
        var groupEl = groupOf(orderPk);
        currentNotePosted = !!(groupEl && groupEl.getAttribute(cfg.postedAttr) === '1');
        if (cfg.dateEnabled) {
            $el('noteDateInput').disabled = currentNotePosted;
        }
        $el('noteCustomerInput').disabled = currentNotePosted;
        // orderDate 来自 group-header 文本，可能带前缀 "📅 "，剥掉
        var dateOnly = (orderDate || '').replace(/^📅\s*/, '').trim();
        $el('noteModal').classList.add('show');
        $el('noteTextarea').value = currentNote || '';
        $el('noteCustomerInput').value = orderCustomer || '';
        if (cfg.dateEnabled) {
            $el('noteDateInput').value = dateOnly || '';
        }
        $el('noteModalOrderInfo').textContent = '📦 ' + (orderDate || '') + ' ' + (orderCustomer || '');
        $el('noteModalTitle').textContent = currentNote ? '✏️ 修改订单' : '📝 订单详情';
        // 过账态下客户/日期是 disabled(对 disabled 元素 focus 是空操作)→ 光标改落备注框
        setTimeout(function () {
            (currentNotePosted ? $el('noteTextarea') : $el('noteCustomerInput')).focus();
        }, 50);
    }

    function closeNoteModal() {
        $el('noteModal').classList.remove('show');
        currentNoteOrderPk = null;
        currentNotePosted = false;
        if (cfg.dateEnabled) {
            $el('noteDateInput').disabled = false;
        }
        $el('noteCustomerInput').disabled = false;
        $el('noteTextarea').value = '';
        $el('noteCustomerInput').value = '';
        if (cfg.dateEnabled) {
            $el('noteDateInput').value = '';
        }
    }

    function clearNote() {
        $el('noteTextarea').value = '';
    }

    function saveNote() {
        if (!currentNoteOrderPk) return;
        var noteText = $el('noteTextarea').value.trim();
        var customerText = $el('noteCustomerInput').value.trim();
        var dateText = cfg.dateEnabled ? $el('noteDateInput').value.trim() : '';
        var payload;
        if (currentNotePosted) {
            // 过账态:只发 order_note —— 后端的复合分支保持 403
            payload = {order_note: noteText};
        } else {
            if (cfg.customerRequired && !customerText) {
                pageToast(cfg.customerLabel + '不能为空', 'warn'); return;
            }
            if (cfg.dateEnabled && cfg.dateRequired && !dateText) {
                pageToast(cfg.dateLabel + '不能为空', 'warn'); return;
            }
            payload = {order_note: noteText};
            // 2026-12-17 装柜补日期后:客户可为空,但若带 date 就必须也带 customer 字段,
            // 否则后端会落到单 order_note 分支而漏更新 date。空串下发由后端复合分支允许。
            if (customerText || cfg.customerRequired || (cfg.dateEnabled && dateText)) {
                payload[cfg.customerPayload] = customerText;
            }
            if (cfg.dateEnabled && dateText) {
                payload.date = dateText;
            }
        }

        fetch(cfg.apiBase + '/' + currentNoteOrderPk, {
            method: 'PATCH',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload)
        })
        .then(function (res) { return res.json(); })
        .then(function (data) {
            if (data.success) {
                updateNoteRow(currentNoteOrderPk, noteText);
                updateNoteBtn(currentNoteOrderPk, noteText);
                if (data[cfg.customerResponse]) {
                    updateCustomerRow(currentNoteOrderPk, data[cfg.customerResponse]);
                }
                if (cfg.dateEnabled && data.date) {
                    updateDateRow(currentNoteOrderPk, data.date);
                }
                if (data.order_num) {
                    updateOrderNumRow(currentNoteOrderPk, data.order_num);
                }
                closeNoteModal();
            } else {
                pageToast('保存失败：' + (data.error || '未知错误'), 'error');
            }
        })
        .catch(function (err) { pageToast('请求失败：' + err, 'error'); });
    }

    // 局部更新客户（订单头部）
    function updateCustomerRow(orderPk, newCustomer) {
        var dateGroup = groupOf(orderPk);
        if (!dateGroup) { location.reload(); return; }
        var customerEl = dateGroup.querySelector(cfg.customerSelector);
        if (customerEl) {
            customerEl.textContent = newCustomer;
        } else if (cfg.customerCreate) {
            // 装柜页：元素原本不存在（订单无 customer）—— 创建插在 group-date 之后
            var dateEl = dateGroup.querySelector('.group-date');
            if (dateEl) {
                var newEl = document.createElement('span');
                newEl.className = 'group-customer';
                newEl.textContent = newCustomer;
                dateEl.parentNode.insertBefore(newEl, dateEl.nextSibling);
            }
        }
    }

    // 局部更新日期（订单头部）
    function updateDateRow(orderPk, newDate) {
        var dateGroup = groupOf(orderPk);
        if (!dateGroup) { location.reload(); return; }
        var dateEl = dateGroup.querySelector('.group-date');
        if (dateEl) {
            dateEl.textContent = cfg.dateRowPrefix + newDate;
        }
    }

    // 局部更新单号（group-header 中的 badge）
    function updateOrderNumRow(orderPk, newOrderNum) {
        var dateGroup = groupOf(orderPk);
        if (!dateGroup) { location.reload(); return; }
        var numEl = dateGroup.querySelector(cfg.numSelector);
        if (numEl) {
            numEl.textContent = cfg.numPrefix + newOrderNum + cfg.numSuffix;
        }
    }

    // 局部更新：备注行（创建/更新/删除）
    function updateNoteRow(orderPk, noteText) {
        var dateGroup = groupOf(orderPk);
        if (!dateGroup) { location.reload(); return; }
        var groupHeader = dateGroup.querySelector('.group-header');
        var noteRow = dateGroup.querySelector('.order-note-row');
        if (noteText) {
            if (noteRow) {
                noteRow.querySelector('.note-text').textContent = noteText;
            } else {
                var newRow = document.createElement('div');
                newRow.className = 'order-note-row';
                newRow.id = 'orderNote' + orderPk;
                newRow.style.cssText = 'background:linear-gradient(90deg, #fff5e1 0%, #ffeaa7 100%); border-left:4px solid #fdcb6e; padding:0.5rem 0.75rem; margin:0.25rem 0; border-radius:6px; font-size:0.9rem; color:#2d3436; display:flex; align-items:flex-start; gap:0.5rem;';
                newRow.innerHTML = '<span style="font-weight:600; flex-shrink:0;">📝 备注：</span><span class="note-text" style="flex:1; white-space:pre-wrap; word-break:break-word;"></span>';
                newRow.querySelector('.note-text').textContent = noteText;
                var table = dateGroup.querySelector('table.record-table');
                if (table) {
                    groupHeader.parentNode.insertBefore(newRow, table);
                } else {
                    groupHeader.parentNode.appendChild(newRow);
                }
            }
        } else {
            if (noteRow) noteRow.remove();
        }
    }

    // 局部更新：按钮样式（无内容去掉高亮，有内容加高亮）
    function updateNoteBtn(orderPk, noteText) {
        var btn = document.querySelector('.note-btn[data-pk="' + orderPk + '"]');
        if (!btn) return;
        btn.setAttribute('data-note', noteText);
        if (noteText) {
            btn.style.boxShadow = '0 0 0 2px #6c5ce7';
            btn.title = '修改备注';
        } else {
            btn.style.boxShadow = '';
            btn.title = '添加备注';
        }
    }

    function bindNoteButtons() {
        document.querySelectorAll('.note-btn').forEach(function (btn) {
            btn.addEventListener('click', function () {
                var pk = this.getAttribute('data-pk');
                var note = this.getAttribute('data-note') || '';
                var orderInfo = this.closest('.group-header');
                var date = orderInfo ? orderInfo.querySelector('.group-date').textContent.trim() : '';
                var customer = orderInfo && orderInfo.querySelector(cfg.customerSelector)
                    ? orderInfo.querySelector(cfg.customerSelector).textContent.trim() : '';
                openNoteModal(pk, date, customer, note);
            });
        });
    }

    function bindModalEvents() {
        // 备注弹框：点击外部关闭、ESC 关闭
        $el('noteModal').addEventListener('click', function (e) {
            if (e.target === this) closeNoteModal();
        });
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && $el('noteModal').classList.contains('show')) {
                closeNoteModal();
            }
        });
    }

    // 暴露全局（模板 onclick 直接调 closeNoteModal/clearNote/saveNote）
    global.openNoteModal = openNoteModal;
    global.closeNoteModal = closeNoteModal;
    global.clearNote = clearNote;
    global.saveNote = saveNote;
    global.updateCustomerRow = updateCustomerRow;
    global.updateDateRow = updateDateRow;
    global.updateOrderNumRow = updateOrderNumRow;
    global.updateNoteRow = updateNoteRow;
    global.updateNoteBtn = updateNoteBtn;
    global.bindNoteButtons = bindNoteButtons;

    bindModalEvents();
    if (cfg.bindNoteButtons) bindNoteButtons();

})(window);
