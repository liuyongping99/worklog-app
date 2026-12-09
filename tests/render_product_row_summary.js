// jsdom 冒烟测试:共享模块 static/js/product_row_utils.js 的行为契约
//
// 覆盖 2026-12-05 迁移出货/入库两页时修掉的 4 个既有缺陷:
//   1. refreshRemarkSummary('row-after-table') 的「明细支数」被渲染成 "12支支"(双支)
//   2. 汇总行文案与三页服务端渲染不一致(缺 📊 / 半角冒号 / 「零码」vs「散码」)
//   3. getUnitHint 的「支+码」之间漏了加号 —— "12支0.5码"
//   4. autoFillQtyFromRemark 只认 input[name="product_name"],
//      认不出出货/入库行内编辑用的 input[data-field="product_name"]
//
// 用法: node tests/render_product_row_summary.js
// 退出码: 0 = 通过,1 = 失败

const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

const ROOT = path.resolve(__dirname, '..');
const SRC = path.join(ROOT, 'static', 'js', 'product_row_utils.js');

const errors = [];
function check(cond, msg) { if (!cond) errors.push(msg); }

const dom = new JSDOM('<!DOCTYPE html><html><body></body></html>', {
  runScripts: 'outside-only',
});
const { window } = dom;
const { document } = window;

// 共享模块是 IIFE,执行后挂 window.ProductRowUtils
window.eval(fs.readFileSync(SRC, 'utf8'));
const U = window.ProductRowUtils;
check(!!U, '共享模块未挂载 window.ProductRowUtils');
if (!U) {
  console.error('❌ render_product_row_summary 失败:\n  - 共享模块未加载');
  process.exit(1);
}

// 件数换算规则(共享模块从 window.PIECE_CONVERSIONS 读)
window.PIECE_CONVERSIONS = [
  { product_name: '测试品', spec_keyword: null, units_per_piece: 10, target_unit: '张' },
];

// ── 1 + 2. 汇总行文案(row-after-table = 出货/入库) ─────────────────────
function buildDateGroup() {
  const dg = document.createElement('div');
  dg.className = 'date-group';
  dg.innerHTML = `
    <table class="record-table"><tbody>
      <tr>
        <td class="remark-cell">12支+3码</td>
        <td class="unit-hint-cell">12支</td>
      </tr>
    </tbody></table>`;
  document.body.appendChild(dg);
  return dg;
}

const dg = buildDateGroup();
U.refreshRemarkSummary(dg, 'row-after-table');
const summaryDiv = dg.querySelector('div.summary-row');
check(summaryDiv !== null, "row-after-table: 未生成表格之后的 div.summary-row");
if (summaryDiv) {
  const txt = summaryDiv.textContent;
  check(txt.indexOf('备注支数：12支+1支散码') >= 0, '备注支数文案不对: ' + txt);
  check(txt.indexOf('明细支数：12支') >= 0, '明细支数文案不对: ' + txt);
  check(txt.indexOf('支支') < 0, '明细支数出现双「支」: ' + txt);
  check(txt.indexOf('📊') >= 0, '汇总行丢了 📊 图标: ' + txt);
  check(txt.indexOf('零码') < 0, '汇总行用了「零码」,应为「散码」: ' + txt);
}

// ── 3. 汇总行文案(tbody-tr = 装柜) ────────────────────────────────────
const dg2 = buildDateGroup();
U.refreshRemarkSummary(dg2, 'tbody-tr');
const summaryTr = dg2.querySelector('tbody tr.summary-row');
check(summaryTr !== null, 'tbody-tr: 未生成 tbody 内的 tr.summary-row');
if (summaryTr) {
  const txt = summaryTr.textContent;
  check(txt.indexOf('备注支数：12支+1支散码') >= 0, 'tbody-tr 备注支数文案不对: ' + txt);
  check(txt.indexOf('明细支数：12支') >= 0, 'tbody-tr 明细支数文案不对: ' + txt);
  check(txt.indexOf('支支') < 0, 'tbody-tr 明细支数出现双「支」: ' + txt);
}

// ── 4. getUnitHint 的「支+码」加号 ────────────────────────────────────
const UNIT_LIST = [
  { product_name: '测试品', spec_keyword: null, is_usingyardforcounting: true, yards_per_piece: 50 },
];
const hint = U.getUnitHint(UNIT_LIST, '测试品', '', 60.5, 'y', '');
check(hint === '1支+10.5码', 'getUnitHint 结果应为 "1支+10.5码",实际: ' + hint);

// ── 5. autoFillQtyFromRemark 认得出 input[data-field=...] ────────────
const dg3 = document.createElement('div');
dg3.innerHTML = `
  <table class="record-table"><tbody><tr>
    <td class="product-name-cell"><input data-field="product_name" value="测试品"></td>
    <td class="spec-cell"><input data-field="specification" value=""></td>
    <td class="qty-cell"><input data-field="quantity" value=""></td>
    <td class="remark-cell"><input data-field="remark" value="3件"></td>
  </tr></tbody></table>`;
document.body.appendChild(dg3);
const remarkInput = dg3.querySelector('input[data-field="remark"]');
U.autoFillQtyFromRemark(remarkInput);
const qtyVal = dg3.querySelector('input[data-field="quantity"]').value;
check(qtyVal === '30', 'autoFillQtyFromRemark 应填 3件 × 10 = 30,实际: ' + qtyVal);

if (errors.length) {
  console.error('❌ render_product_row_summary 失败:');
  errors.forEach(e => console.error('  - ' + e));
  process.exit(1);
}
console.log('✅ render_product_row_summary 通过:汇总行文案 + getUnitHint 加号 + autoFill 选择器 全部 OK');
