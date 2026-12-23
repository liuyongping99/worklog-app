/* 人工核查五分类弹框（2026-12-19 建，2026-12-23 增「标签未标明颜色」）
 * 三页共用；由页面注入 window.VERDICT_MODAL_CFG = {apiPrefix: '/api/v1/xxx-orders'}。
 * 挂载 window.openVerdictModal(imgId, btn, onDone)，共享模板的「✓确认通过」按钮改调它。
 * 选项：ocr_error / ai_compare_error / business_pass / handwritten / no_color_on_label；
 * ocr_error 后端会额外写 ocr_review_decisions.json（golden set 源），前端无需填期望。
 */
(function () {
  'use strict';

  var OPTIONS = [
    {value: 'ocr_error', label: 'OCR 错误', desc: '识别文本有误 → 自动加入 golden set'},
    {value: 'ai_compare_error', label: 'AI 比对错误', desc: 'OCR 文本对，但比对结论错 → 只留痕'},
    {value: 'business_pass', label: '业务放行', desc: '标签看懂了，按业务实际放行 → 只留痕'},
    {value: 'handwritten', label: '手写涂改', desc: '涂改手写，OCR 无解 → 只留痕'},
    {value: 'no_color_on_label', label: '标签未标明颜色', desc: '标签上没写颜色，颜色差异不作比对依据 → 只留痕'}
  ];

  function cfg() {
    return window.VERDICT_MODAL_CFG || {};
  }

  function closeDialog(d) {
    if (d && d.parentNode) d.parentNode.removeChild(d);
  }

  window.openVerdictModal = function (imgId, btn, onDone) {
    if (!imgId) return;
    var apiPrefix = cfg().apiPrefix || '';

    var d = document.createElement('dialog');
    d.className = 'pg-confirm verdict-dialog';
    var rows = OPTIONS.map(function (o) {
      return '<label class="verdict-opt" style="display:flex;align-items:flex-start;gap:10px;' +
        'padding:10px 12px;border:0.5px solid var(--border,#ccc);border-radius:8px;' +
        'margin-bottom:8px;cursor:pointer;">' +
        '<input type="radio" name="verdict" value="' + o.value + '" style="margin-top:2px;">' +
        '<span>' +
        '<span style="display:block;font-size:13px;font-weight:500;">' + o.label + '</span>' +
        '<span style="display:block;font-size:12px;color:var(--muted-foreground,#666);">' + o.desc + '</span>' +
        '</span></label>';
    }).join('');
    d.innerHTML =
      '<div class="pg-confirm-box" style="min-width:380px;max-width:520px;">' +
      '<div class="pg-confirm-body" style="padding:1rem 1.25rem;">' +
      '<div class="pg-confirm-title" style="font-size:15px;font-weight:500;margin-bottom:2px;">人工判定 · 商品标签比对</div>' +
      '<div style="font-size:12px;color:var(--muted-foreground,#666);margin-bottom:16px;">图 #' + imgId + ' · 请选择判定类型</div>' +
      rows +
      '</div>' +
      '<menu class="pg-confirm-actions" style="display:flex;gap:8px;justify-content:flex-end;padding:0 1.25rem 1rem;">' +
      '<button type="button" value="cancel" class="pg-btn pg-btn-ghost">取消</button>' +
      '<button type="button" value="ok" class="pg-btn pg-btn-primary">确认判定并放行</button>' +
      '</menu></div>';
    document.body.appendChild(d);

    var okBtn = d.querySelector('button[value="ok"]');
    var cancelBtn = d.querySelector('button[value="cancel"]');
    okBtn.disabled = true;
    d.querySelectorAll('input[name="verdict"]').forEach(function (r) {
      r.addEventListener('change', function () { okBtn.disabled = false; });
    });
    cancelBtn.addEventListener('click', function () { closeDialog(d); });
    d.addEventListener('cancel', function (e) { e.preventDefault(); closeDialog(d); });

    okBtn.addEventListener('click', function () {
      var picked = d.querySelector('input[name="verdict"]:checked');
      if (!picked) return;
      var verdict = picked.value;
      var origText = okBtn.textContent;
      okBtn.disabled = true;
      okBtn.textContent = '提交中...';
      fetch(apiPrefix + '/images/' + imgId + '/manual-verify', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({verified: true, verdict: verdict, reason: '人工判定:' + verdict})
      }).then(function (r) { return r.json(); }).then(function (data) {
        closeDialog(d);
        if (data.success) {
          if (typeof onDone === 'function') onDone(verdict);
        } else {
          if (typeof pageToast === 'function') pageToast('判定失败: ' + (data.error || ''), 'error');
        }
      }).catch(function () {
        closeDialog(d);
        if (typeof pageToast === 'function') pageToast('请求失败', 'error');
      });
      okBtn.textContent = origText;
    });

    if (typeof d.showModal === 'function') d.showModal();
    else d.setAttribute('open', '');
  };
})();
