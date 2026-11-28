// 回归：过账 / 扣减结果视图的「业务日期」提示
// 口径本身不变(A4: occurred_at 取订单头 date)，但文案不能写死「不是今天」——
// 单据日期恰好等于今天时会显示「（2026-11-26），不是今天」这种自相矛盾的话。
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const assert = require('assert');

const ROOT = path.resolve(__dirname, '..');
const tpl = fs.readFileSync(
    path.join(ROOT, 'templates', '_stock_posting_modal.html'), 'utf8');

// 只取两个纯函数(不依赖 DOM)，避免把整段 script 拉进 vm
const start = tpl.indexOf('function _spTodayStr()');
const end = tpl.indexOf('function _renderStockPostResult(d)');
if (start < 0 || end < 0 || end < start) throw new Error('模板里未找到目标函数');
const src = tpl.slice(start, end);

const escHtml = s => String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
const sandbox = { Date, escHtml };
vm.createContext(sandbox);
vm.runInContext(src, sandbox);

const today = sandbox._spTodayStr();
const todayHint = sandbox._spBizDateHint(today);
const oldHint = sandbox._spBizDateHint('2026-11-19');
const emptyHint = sandbox._spBizDateHint('');

console.log('today =', today);
console.log('[单据日期=今天]', todayHint);
console.log('[单据日期=旧单]', oldHint);
console.log('[空日期]       ', emptyHint);

assert(todayHint.includes('恰为今天'), '今天开的单应标明「恰为今天」');
assert(!todayHint.includes('不是今天'), '今天开的单不能再说「不是今天」');
assert(todayHint.includes('不是过账操作时间'), '今天开的单也要说明来源');
assert(oldHint.includes('不是今天（' + today + '）'), '旧单要提示与今天的差别');
assert(oldHint.includes('补录旧单会归到业务发生日'), '旧单要说明归账口径');
assert(emptyHint.includes('-'), '空日期要有占位符');
assert(!tpl.includes('），不是今天。</div>'), '模板里仍残留写死的「不是今天」');
assert(tpl.includes('_spBizDateHint(d.occurred_at)'), '结果视图没有调用新的提示函数');

// 整段内联 script 语法自检：历史上注释里混入闭合标签会截断整个脚本块
const jsBlock = tpl.match(/<script>([\s\S]*?)<\/script\s*>/i);
if (!jsBlock) throw new Error('模板里未找到内联 script 块');
new Function(jsBlock[1]);  // 只编译，不执行（不依赖 DOM）

console.log('✅ 全部断言通过；模板内联 script 语法自检通过');
