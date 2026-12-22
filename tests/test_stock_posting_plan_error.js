// 回归：过账弹框必须列出本单全部明细
// 2026-12-22 实测 TD-2026-12-21-012：3 条明细只显示 2 条。
// 根因：第 1 条(45 支→张)缺换算规则 → planned_qty=null，余额对账表过滤掉它；
//       它又是 pending(还没过账) → 跳过表也不收 → 弹框里彻底消失。
// 修复：后端带出 planned_error，前端新增「无法折算」块列出这类行。

const fs = require('fs');
const vm = require('vm');
const path = require('path');
const assert = require('assert');

const ROOT = path.resolve(__dirname, '..');
const tpl = fs.readFileSync(
    path.join(ROOT, 'templates', '_stock_posting_modal.html'), 'utf8');

// 只取 _renderStockPostModal 本体（不依赖 DOM 的部分由 sandbox 提供）
const start = tpl.indexOf('function _renderStockPostModal(d)');
const end = tpl.indexOf('function closeStockPostModal()');
if (start < 0 || end < 0 || end < start) throw new Error('未找到 _renderStockPostModal');
const src = tpl.slice(start, end);

const escHtml = s => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const _spFmtQty = v => (v === null || v === undefined || v === '') ? '-'
    : String(Math.round(Number(v) * 1e6) / 1e6);
const STOCK_BIZ = { label: '出货', verb: '扣减', doneWord: '扣减', icon: '📤', sign: -1 };
const body = { innerHTML: '' };
const modal = { classList: { add() {} } };
const document = { getElementById: id => id === 'stockPostBody' ? body : modal };

const sandbox = {
    escHtml, _spFmtQty, STOCK_BIZ, document,
    _stockPostCtx: { orderId: null, status: null },
};
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

// 复刻订单 1718 的 /stock-status 返回（3 条，1 条折算失败）
const d = {
    order: { id: 1718, date: '2026-12-22' },
    warehouse: { name: '主仓', code: 'MAIN' },
    counts: { total: 3, posted: 0, skipped: 0, pending: 3 },
    cross_doc_hint: { enabled: false },
    not_tracking: [],
    items: [
        { record_id: 5376, product_id: 216, product_name: '日本纸777/700',
          specification: '1.0', raw_quantity: '45', raw_unit: '支',
          state: 'pending', planned_qty: null,
          planned_error: '无「支→张」换算规则',
          balance: 4800, balance_after: null, balance_unit: '张', is_tracking: 1 },
        { record_id: 5377, product_id: 222, product_name: '日本纸616/516',
          specification: '1.0', raw_quantity: '1100', raw_unit: '张',
          state: 'pending', planned_qty: -1100, planned_error: null,
          balance: 10700, balance_after: 9600, balance_unit: '张', is_tracking: 1 },
        { record_id: 5378, product_id: 2479, product_name: '65度A级白色',
          specification: '1.4*3.0*40码', raw_quantity: '36', raw_unit: '支',
          state: 'pending', planned_qty: -1440, planned_error: null,
          balance: 1440, balance_after: 0, balance_unit: '码', is_tracking: 1 },
    ],
};

// 确认按钮 stub（渲染函数会设置 disabled / style / title）
const confirmBtn = { disabled: false, style: {}, title: '' };
document.getElementById = id => id === 'stockPostBody' ? body
    : id === 'stockPostConfirmBtn' ? confirmBtn : modal;

// ── 场景 1：有缺失（旧数据，can_post=false, has_blocking_issues=true）──
d.can_post = false;
d.has_blocking_issues = true;
d.blocking_count = 1;
sandbox._renderStockPostModal(d);
let html = body.innerHTML;

// 3 条明细的品名都必须出现在弹框里
assert(html.includes('日本纸777/700'), '折算失败的明细消失了');
assert(html.includes('日本纸616/516'), '正常明细1消失了');
assert(html.includes('65度A级白色'), '正常明细2消失了');
assert(html.includes('无「支→张」换算规则'), '折算失败原因没显示');
assert(html.includes('无法折算'), '缺少无法折算提示块');
assert(html.includes('本次将跳过'), '缺少跳过口径说明');
// 整单拦截态
assert(html.includes('不能扣减'), '缺少整单拦截提示');
assert(html.includes('逐行改正'), '缺少「逐行改正」指引');
assert(confirmBtn.disabled === true, '有缺失时确认按钮必须禁用');
assert(confirmBtn.title.includes('缺失'), '禁用按钮要有原因说明');

// ── 场景 2：改对了（can_post=true, 无缺失）→ 按钮恢复 ──
d.can_post = true;
d.has_blocking_issues = false;
d.blocking_count = 0;
d.items.forEach(it => { if (it.planned_error) { it.planned_error = null; it.planned_qty = -54000; } });
sandbox._renderStockPostModal(d);
html = body.innerHTML;
assert(!html.includes('不能扣减'), '无缺失时不该显示拦截提示');
assert(confirmBtn.disabled === false, '无缺失时确认按钮必须恢复可用');

// 整段内联 script 语法自检（注释里若混入闭合标签会截断脚本）
const jsBlock = tpl.match(/<script>([\s\S]*?)<\/script\s*>/i);
if (!jsBlock) throw new Error('模板里未找到内联 script 块');
new Function(jsBlock[1]);

console.log('✅ 3 条明细全可见；缺失时整单拦截+按钮禁用；改对后恢复；script 语法自检通过');
