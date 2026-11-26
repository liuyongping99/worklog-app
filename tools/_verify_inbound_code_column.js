// 验证「商品编号独立成列」后，表头 / JS 建行 / 共享弹窗插行 / AI 比对列定位 对齐。
// 2026-11-24 扩展:入库 + 出货 + 装柜三页都是 10 列(装柜本轮补齐商品编号列);
// 出货页「未匹配」由页面钩子 window.productCodeMissingHtml 决定(红色),入库/装柜回退「—」。
// 跑法: node tools/_verify_inbound_code_column.js
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const read = p => fs.readFileSync(path.join(ROOT, 'templates', p), 'utf8');
const inbound = read('inbound-records.html');
const shipping = read('shipping-records.html');
const loading = read('loading-orders.html');
const modal = read('_smart_add_modal.html');
const imgScript = read('_record_image_script.html');

// 与 tests/render_check.js 同款：大括号配对抽取完整函数体
function extractFunc(src, name) {
  let re = new RegExp('function\\s+' + name + '\\s*\\([^)]*\\)\\s*\\{');
  let m = re.exec(src);
  if (!m) return '';
  let i = m.index + m[0].length, depth = 1;
  while (i < src.length && depth > 0) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}') depth--;
    i++;
  }
  return src.substring(m.index, i);
}

const dom = new JSDOM('<!DOCTYPE html><html><body></body></html>', { runScripts: 'outside-only' });
const { window } = dom;
const { document } = window;
let failed = 0;
function check(cond, label, extra) {
  console.log((cond ? '  OK   ' : '  FAIL ') + label + (extra ? '  → ' + extra : ''));
  if (!cond) failed++;
}

function realThead(tpl, label) {
  // 装柜页 thead 带 data-page-node-id 属性,不能写死 `<thead>`
  const m = tpl.match(/<table class="record-table[\s\S]*?<thead[^>]*>([\s\S]*?)<\/thead>/);
  if (!m) { console.error('FAIL: 找不到 ' + label + ' 的 record-table 表头'); process.exit(1); }
  const table = document.createElement('table');
  table.className = 'record-table';
  // Jinja 注释里的 `<th>` 字样会被 jsdom 当成真元素,先剥掉再解析
  const headHtml = m[1].replace(/\{#[\s\S]*?#\}/g, '');
  table.innerHTML = '<thead>' + headHtml + '</thead><tbody></tbody>';
  document.body.appendChild(table);
  return table;
}

// ── 真实模板表头 ──
const inTable = realThead(inbound, '入库');
const shTable = realThead(shipping, '出货');
const loTable = realThead(loading, '装柜');
function headInfo(table) {
  const ths = Array.from(table.querySelectorAll('thead th'));
  return {
    ths,
    code: ths.findIndex(th => th.classList.contains('product-code-col')),
    // 装柜页表头叫「品名」,其余两页叫「商品名称」
    name: ths.findIndex(th => ['商品名称', '品名'].indexOf(th.textContent.trim()) > -1),
    spec: ths.findIndex(th => th.classList.contains('spec-cell')),
  };
}
const inH = headInfo(inTable), shH = headInfo(shTable), loH = headInfo(loTable);
console.log('\n--- 表头（真实模板）---');
console.log('入库: ' + inH.ths.map(t => t.textContent.trim()).join(' | '));
console.log('出货: ' + shH.ths.map(t => t.textContent.trim()).join(' | '));
console.log('装柜: ' + loH.ths.map(t => t.textContent.trim()).join(' | '));
check(inH.ths.length === 10 && shH.ths.length === 10 && loH.ths.length === 10,
      '三页表头都是 10 列',
      '入库=' + inH.ths.length + ' 出货=' + shH.ths.length + ' 装柜=' + loH.ths.length);
check(inH.code === 2 && shH.code === 2 && loH.code === 2, '编号列都在索引 2');
check(inH.code < inH.name && shH.code < shH.name && loH.code < loH.name,
      '编号列都在商品名称之前');
check(inH.spec === 4 && shH.spec === 4 && loH.spec === 4,
      '规格 th 都带 spec-cell（供 AI 比对列定位）');
check(/\.shipping-page \.record-table \.product-code-missing \{[^}]*color: #d63031/.test(shipping),
      '出货页 CSS 有红色「未匹配」');
check(shipping.indexOf('window.productCodeMissingHtml = function()') > -1,
      '出货页暴露未匹配钩子');

// ── mock 依赖，把建行函数 eval 进 jsdom ──
window.eval(`
  var escHtml = function(s){ if(s==null) return ''; return String(s)
      .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); };
  var escAttr = escHtml;
  var mismatchIcon = function(){ return ''; };
  var invalidQtyIcon = function(){ return 'X'; };
  var importFlagTitle = function(){ return ''; };
  var readImportFlags = function(){ return {mismatch:'',pieceMismatch:'',qtyInvalid:false,combined:'',detail:null}; };
  var checkInboundMismatch = function(){ return ''; };
  var checkPieceMismatch = function(){ return ''; };
  var getInboundUnitHint = function(){ return ''; };
  var getPieceHint = function(){ return ''; };
  var bindInboundRowEvents = function(){};
  var importFlagPrefix = function(){ return ''; };
  var applyImportFlagClass = function(){};
  var _smartFillOrderPk = 1;
`);
['productUnitTipText', 'productCodeInnerHtml', 'productCodeCellHtml', 'buildInboundRecordRow'].forEach(function(n) {
  const src = extractFunc(inbound, n);
  if (!src) { console.error('FAIL: 抽取失败 ' + n); process.exit(1); }
  window.eval(src);
});
const builderSrc = extractFunc(modal, 'buildShippingRecordRow');
if (!builderSrc) { console.error('FAIL: 抽取 buildShippingRecordRow 失败'); process.exit(1); }
window.eval(builderSrc);

const matched = {
  id: 1, product_name: '环保杂胶', specification: '1.0白中', quantity: '10',
  unit: 'y', remark: '', product_code: '02100131', verified: false,
  verified_warnings: '{}'
};
const unmatched = Object.assign({}, matched, { product_code: '' });

console.log('\n--- JS 建行（入库本地批量添加）---');
const inTbody = inTable.querySelector('tbody');
const rowA = window.buildInboundRecordRow(matched, 1, inTbody);
check(rowA.children.length === 10, 'buildInboundRecordRow = 10 个 td', rowA.children.length + ' 个');
check(rowA.children[2].textContent.trim() === '02100131', '第 3 列是编号');
check(rowA.children[3].classList.contains('product-name-cell'), '第 4 列是商品名称');
check(rowA.children[4].textContent.trim() === '1.0白中', '规格 textContent 未被编号污染');

console.log('\n--- 共享弹窗插行：入库目标（无钩子 → 「—」）---');
window.productCodeMissingHtml = undefined;
const rowB = window.buildShippingRecordRow(unmatched, inTbody);
check(rowB.children.length === 10, '入库表 = 10 个 td', rowB.children.length + ' 个');
check(rowB.children[2].classList.contains('product-code-cell'), '第 3 列是编号');
check(rowB.children[2].textContent.trim() === '—', '未匹配回退「—」',
      rowB.children[2].textContent.trim());

console.log('\n--- 共享弹窗插行：出货目标（钩子 → 红色「未匹配」）---');
window.productCodeMissingHtml = function() {
  return '<span class="product-code-missing" title="商品档案中未找到匹配的编号">未匹配</span>';
};
const shTbody = shTable.querySelector('tbody');
const rowD = window.buildShippingRecordRow(matched, shTbody);
check(rowD.children.length === 10, '出货表 = 10 个 td', rowD.children.length + ' 个');
check(rowD.children[2].textContent.trim() === '02100131', '匹配时显示编号');
const rowE = window.buildShippingRecordRow(unmatched, shTbody);
check(rowE.children[2].querySelector('.product-code-missing') !== null,
      '未匹配时是红色标记 span');
check(rowE.children[2].textContent.trim() === '未匹配', '文案为「未匹配」',
      rowE.children[2].textContent.trim());
window.productCodeMissingHtml = undefined;

console.log('\n--- 共享弹窗插行：装柜目标（2026-11-24 起 10 列，有编号列）---');
['productUnitTipText', 'loadingCodeBadgeHtml'].forEach(function(n) {
  const src = extractFunc(loading, n);
  check(!!src, '抽取装柜页 ' + n + ' 成功');
  if (src) window.eval(src);
});
window.productCodeBadgeHtml = function(code, auxUnit) {
  return window.loadingCodeBadgeHtml(code, auxUnit);
};
const loTbody = loTable.querySelector('tbody');
const rowC = window.buildShippingRecordRow(
  Object.assign({}, matched, {product_aux_unit: '1吨=5818码'}), loTbody);
check(rowC.children.length === 10, '装柜表 = 10 个 td', rowC.children.length + ' 个');
check(!!rowC.querySelector('.product-code-cell'), '装柜也有商品编号列');
check((rowC.querySelector('.product-code-badge') || {}).getAttribute
      && rowC.querySelector('.product-code-badge').getAttribute('title') === '辅单位：1吨=5818码',
      '装柜编号悬浮提示读 product.aux_unit 原文');

console.log('\n--- AI 比对列定位（规格是第 5 列）---');
window.eval(extractFunc(imgScript, '_ensureMatchColumn'));
[['入库', inTable, rowA], ['出货', shTable, rowD], ['装柜', loTable, rowC]].forEach(function(entry) {
  const label = entry[0], table = entry[1], row = entry[2];
  const dataRow = document.createElement('tr');
  dataRow.innerHTML = row.innerHTML;
  table.querySelector('tbody').appendChild(dataRow);
  window._ensureMatchColumn(table, dataRow, '<span>AI</span>');
  const ths = Array.from(table.querySelectorAll('thead th'));
  const matchIdx = ths.findIndex(th => th.classList.contains('match-col'));
  const specIdx = ths.findIndex(th => th.classList.contains('spec-cell'));
  check(matchIdx === specIdx + 1, label + '：AI 比对列插在「规格」之后',
        'specIdx=' + specIdx + ' matchIdx=' + matchIdx);
});

console.log('\n--- 商品编号悬浮提示（2026-11-24）---');
check(shipping.indexOf('window.productCodeBadgeHtml = function(') > -1,
      '出货页暴露编号徽章钩子');
['productUnitTipText', 'productCodeInnerHtml'].forEach(function(n) {
  const src = extractFunc(shipping, n);
  check(!!src, '抽取出货页 ' + n + ' 成功');
  if (src) window.eval(src);
});
window.productCodeBadgeHtml = function(code, auxUnit) {
  return window.productCodeInnerHtml(code, auxUnit);
};
const tipRec = Object.assign({}, matched, {
  product_aux_unit: '1支=46码',
  piece_hint: '100张/件'  // 故意塞入换算结果，确认悬浮提示不会读它
});
const tipRow = window.buildShippingRecordRow(tipRec, shTbody);
const tipBadge = tipRow.querySelector('.product-code-badge');
const tipText = tipBadge ? (tipBadge.getAttribute('title') || '') : '';
check(tipText === '辅单位：1支=46码',
      '新增行悬浮提示只读 product.aux_unit 原文', tipText);
check(tipBadge && tipBadge.textContent.trim() === '02100131',
      '悬浮提示不影响编号本身显示');

console.log('\n' + (failed ? 'FAILED: ' + failed + ' 项' : 'ALL PASS'));
process.exit(failed ? 1 : 0);
