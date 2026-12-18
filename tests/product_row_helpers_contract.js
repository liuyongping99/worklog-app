// 契约测试：ProductRowUtils.installPageHelpers 三页薄包装/图标统一安装器
// 跑法: node tests/product_row_helpers_contract.js
// 验：① 三页所有裸函数名挂载 ② UNIT_LIST/summaryMode 绑定 ③ 图标统一 ⚠️/ℹ️ ④ 重名/别名映射
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

const MODULE = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'product_row_utils.js'), 'utf8');

const CONFIGS = {
  shipping: {
    unitList: [{product_name:'P', spec_keyword:'S', unit:'支', auxiliary_unit:'码', unit_per_aux:2}],
    summaryMode: 'row-after-table',
    names: {}   // 用标准名
  },
  inbound: {
    unitList: [{product_name:'I', spec_keyword:'T', unit:'支'}],
    summaryMode: 'row-after-table',
    names: {
      getUnitHint: 'getInboundUnitHint',
      checkMismatch: 'checkInboundMismatch',
      applyMismatchClass: 'applyInboundMismatch',
      refreshRemarkSummary: 'recalcInboundSummary'
    }
  },
  loading: {
    unitList: [{product_name:'L', spec_keyword:'U', unit:'支'}],
    summaryMode: 'tbody-tr',
    names: {
      getUnitHint: 'getLoadingUnitHint',
      checkMismatch: 'checkLoadingMismatch',
      mismatchIcon: 'loadingMismatchIcon',
      applyMismatchClass: 'applyLoadingMismatch',
      refreshRemarkSummary: 'recalcLoadingSummary'
    }
  }
};

// 每页模板实际调用的裸函数名（从实测盘点固化）
const EXPECTED = {
  shipping: ['findPieceConversion','extractPiecesFromRemark','getPieceHint','calcPieceQuantity',
    'checkPieceMismatch','autoFillQtyFromRemark','findUnit','getUnitHint','checkMismatch',
    'refreshRemarkSummary','mismatchIcon','invalidQtyIcon','applyMismatchClass',
    'applyInvalidQtyClass','isInvalidQty'],
  inbound: ['findPieceConversion','extractPiecesFromRemark','getPieceHint','calcPieceQuantity',
    'checkPieceMismatch','autoFillQtyFromRemark','getInboundUnitHint','checkInboundMismatch',
    'mismatchIcon','invalidQtyIcon','applyInboundMismatch','recalcInboundSummary'],
  loading: ['findPieceConversion','extractPiecesFromRemark','getPieceHint','calcPieceQuantity',
    'checkPieceMismatch','autoFillQtyFromRemark','getLoadingUnitHint','checkLoadingMismatch',
    'loadingMismatchIcon','applyLoadingMismatch','recalcLoadingSummary']
};

let failures = 0;
function assert(cond, msg) {
  if (cond) console.log('  PASS', msg);
  else { console.log('  FAIL', msg); failures++; }
}

function setup(page) {
  const cfg = CONFIGS[page];
  const dom = new JSDOM('<!DOCTYPE html><body></body>', { url: 'http://localhost/', runScripts: 'dangerously' });
  const w = dom.window;
  // 共享模块依赖的全局小工具（common.js 提供），打桩避免 ReferenceError
  const bootstrap = `
    window.PIECE_CONVERSIONS = [];
    window.escHtml = function(s){ return String(s==null?'':s); };
    window.escAttr = function(s){ return String(s==null?'':s); };
    window.confirmDialog = function(){ return true; };
    window.showLoading = function(){}; window.hideLoading = function(){};
    window.showBtnLoading = function(){}; window.hideBtnLoading = function(){};
    ${MODULE}
    window.RECORD_CFG = ${JSON.stringify(cfg)};
    ProductRowUtils.installPageHelpers(window.RECORD_CFG);
  `;
  const s = w.document.createElement('script');
  s.textContent = bootstrap;
  w.document.body.appendChild(s);
  return w;
}

function run() {
  for (const page of ['shipping', 'inbound', 'loading']) {
    console.log(`\n=== ${page}: 裸函数名挂载 ===`);
    const w = setup(page);
    for (const fn of EXPECTED[page]) {
      assert(typeof w[fn] === 'function', page + '.' + fn + ' 已挂载');
    }
  }

  console.log('\n=== 图标统一 ⚠️/ℹ️ ===');
  let w = setup('shipping');
  assert(w.mismatchIcon('warn') === '⚠️', '出货 mismatch warn = ⚠️');
  assert(w.mismatchIcon('info').trim() === 'ℹ️', '出货 mismatch info = ℹ️');
  assert(w.invalidQtyIcon().indexOf('⚠️') !== -1, '出货 invalidQtyIcon = ⚠️');
  w = setup('inbound');
  assert(w.mismatchIcon('warn') === '⚠️', '入库 mismatch warn = ⚠️');
  assert(w.invalidQtyIcon().indexOf('⚠️') !== -1, '入库 invalidQtyIcon = ⚠️');
  w = setup('loading');
  assert(w.loadingMismatchIcon('warn') === '⚠️', '装柜 loadingMismatchIcon warn = ⚠️');

  console.log('\n=== UNIT_LIST 绑定（getUnitHint 走各页 unitList）===');
  w = setup('shipping');
  // findUnit 用 unitList 匹配：给一个能命中的 product/spec
  const hit = w.findUnit('P', 'Sx');
  assert(hit && hit.unit === '支', '出货 findUnit 用注入的 unitList');
  w = setup('inbound');
  const hit2 = w.getInboundUnitHint('I', 'T', '1', '', '');
  assert(typeof hit2 === 'string', '入库 getInboundUnitHint 可调用（用注入 unitList）');

  console.log('\n=== summaryMode 绑定（refreshRemarkSummary 不抛错）===');
  w = setup('shipping');
  const dg = w.document.createElement('div');
  w.document.body.appendChild(dg);
  try { w.refreshRemarkSummary(dg); assert(true, '出货 row-after-table 模式可调用'); }
  catch (e) { assert(false, '出货 row-after-table 模式可调用: ' + e.message); }
  w = setup('loading');
  // refreshRemarkSummary 内部取 dateGroup.querySelector('.record-table tbody')，需给对结构
  const grp = w.document.createElement('div');
  const table = w.document.createElement('table');
  table.className = 'record-table';
  const tb = w.document.createElement('tbody');
  table.appendChild(tb); grp.appendChild(table); w.document.body.appendChild(grp);
  try { w.recalcLoadingSummary(grp); assert(true, '装柜 tbody-tr 模式可调用'); }
  catch (e) { assert(false, '装柜 tbody-tr 模式可调用: ' + e.message); }

  console.log('\n' + (failures === 0 ? 'RESULT: ALL PASS' : `RESULT: ${failures} FAILURES`));
  process.exit(failures === 0 ? 0 : 1);
}
run().catch(e => { console.error('ERROR', e); process.exit(2); });
