// stock_posted_note_check — 三页备注弹框「过账时只发 order_note」的 jsdom 检查
//
// 背景:2026-12-02「过账后补充订单图与订单备注」—— 已过账的单允许改订单头备注,
// 但后端的「多字段复合分支」保持 403(改日期/客户仍需红字冲销)。
// 所以前端在过账态必须只提交 {order_note}。
//
// 跑法: node tests/stock_posted_note_check.js
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

const PAGES = [
  {
    name: 'shipping',
    file: 'shipping-records.html',
    groupAttr: 'data-order-id',
    counterpart: 'noteCustomerInput',   // 过账时要禁掉的「客户」输入框
    nonPostedKeys: ['order_note', 'customer', 'date'],
  },
  {
    name: 'inbound',
    file: 'inbound-records.html',
    groupAttr: 'data-order-id',
    counterpart: 'noteCustomerInput',   // 入库页复用同一个 id（内容是供应商）
    nonPostedKeys: ['order_note', 'supplier', 'date'],
  },
  {
    name: 'loading',
    file: 'loading-orders.html',
    groupAttr: 'data-order-pk',
    counterpart: 'noteCustomerInput',   // 装柜页只有客户+备注（无日期）
    nonPostedKeys: ['order_note', 'customer'],
  },
];

function extractFunc(src, name) {
  const re = new RegExp('function\\s+' + name + '\\s*\\([^)]*\\)\\s*\\{');
  const m = re.exec(src);
  if (!m) return null;
  let i = m.index + m[0].length;
  let depth = 1;
  while (i < src.length && depth > 0) {
    if (src[i] === '{') depth++;
    else if (src[i] === '}') depth--;
    i++;
  }
  return src.substring(m.index, i);
}

const errors = [];
function check(cond, msg) { if (!cond) errors.push(msg); }

// ── 每页跑 5 个 case ──────────────────────────────────────────
for (const page of PAGES) {
  const src = fs.readFileSync(
    path.join(__dirname, '..', 'templates', page.file), 'utf8');

  const fnOpen = extractFunc(src, 'openNoteModal');
  const fnSave = extractFunc(src, 'saveNote');
  const fnClose = extractFunc(src, 'closeNoteModal');
  check(fnOpen, `${page.name}: 找不到 openNoteModal`);
  check(fnSave, `${page.name}: 找不到 saveNote`);
  check(fnClose, `${page.name}: 找不到 closeNoteModal`);
  if (!fnOpen || !fnSave || !fnClose) continue;

  // 断言三处都涉及 currentNotePosted
  check(/currentNotePosted/.test(fnOpen), `${page.name}: openNoteModal 必须读写 currentNotePosted`);
  check(/currentNotePosted/.test(fnSave), `${page.name}: saveNote 必须用 currentNotePosted 决定 payload`);
  check(/currentNotePosted/.test(fnClose), `${page.name}: closeNoteModal 必须复位 currentNotePosted`);

  // ── 搭最小 DOM ──
  const dom = new JSDOM(`<!DOCTYPE html><html><body>
    <div class="date-group" ${page.groupAttr}="77" data-posted="1"></div>
    <div id="noteModal"><span id="noteModalOrderInfo"></span>
      <span id="noteModalTitle"></span>
      <input id="noteDateInput" value="">
      <input id="noteCustomerInput" value="">
      <textarea id="noteTextarea"></textarea>
    </div></body></html>`,
    // ⚠️ runScripts: 'outside-only' 不能省 —— 默认的 JSDOM 窗口没有自己的脚本上下文,
    //    window.eval() 会把函数声明挂到 Node 的 global 上(window.openNoteModal 仍是 undefined),
    //    下面的 case 全部报 "is not a function"。这个选项只为拿到「窗口自己的 eval」,不跑页面脚本。
    { url: 'http://localhost/', runScripts: 'outside-only' });

  const { window } = dom;
  const doc = window.document;
  const stubs = `
    var currentNoteOrderPk = null;
    var currentNotePosted = false;
    function pageToast(m, t) {}
    function updateNoteRow() {}
    function updateNoteBtn() {}
    function updateCustomerRow() {}
    function updateOrderNumRow() {}
    var fetch = function(url, opts) {
      window.__lastFetch = {url: url, body: JSON.parse(opts.body)};
      return Promise.resolve({json: function(){ return Promise.resolve({success:true}); }});
    };
  `;

  const code = stubs + '\n' + fnOpen + '\n' + fnSave + '\n' + fnClose;
  window.eval(code);

  // ── Case 1: 过账单 → 对手方输入框禁掉 ──
  window.openNoteModal(77, '2026-12-02', '测试客户', '旧备注');
  check(window.currentNotePosted === true, `${page.name}: 过账单的 currentNotePosted 应为 true`);
  check(doc.getElementById(page.counterpart).disabled === true,
    `${page.name}: 过账单必须禁掉 ${page.counterpart}`);
  if (page.name !== 'loading') {
    check(doc.getElementById('noteDateInput').disabled === true,
      `${page.name}: 过账单必须禁掉 noteDateInput`);
  }

  // ── Case 2: 过账单 → 只发 order_note ──
  // ⚠️ 对手方输入框必须填**非空**值:openNoteModal 本来就会把它填上,清空等于测了一个
  //    真实页面不会出现的状态 —— 那样装柜页「过账态仍泄漏 customer」的写法也能拿到单字段 body。
  doc.getElementById('noteTextarea').value = '新备注';
  doc.getElementById(page.counterpart).value = '测试客户';
  window.__lastFetch = null;
  window.saveNote();
  // saveNote 提前 return 时没发 fetch → 兜底成 {} 让断言给出可读信息,
  // 而不是让脚本崩在 TypeError 上把前面攒的 errors 吞掉。
  const body1 = window.__lastFetch ? window.__lastFetch.body : {};
  check(Object.keys(body1).length === 1 && body1.order_note === '新备注',
    `${page.name}: 过账单只能提交 {order_note},实际 ${JSON.stringify(body1)}`);

  // ── Case 3: closeNoteModal 复位 ──
  window.closeNoteModal();
  check(window.currentNotePosted === false, `${page.name}: closeNoteModal 必须复位 currentNotePosted`);
  check(doc.getElementById(page.counterpart).disabled === false,
    `${page.name}: closeNoteModal 必须复位输入框的 disabled`);

  // ── Case 4: 非过账单 → 行为不变 ──
  doc.querySelector('.date-group').setAttribute('data-posted', '0');
  window.openNoteModal(77, '2026-12-02', '测试客户', '旧备注');
  check(window.currentNotePosted === false, `${page.name}: 非过账单的 currentNotePosted 应为 false`);
  check(doc.getElementById(page.counterpart).disabled === false,
    `${page.name}: 非过账单不该禁掉输入框`);

  // ── Case 5: 非过账单 → payload 形状一字未改(精确 key 集合)──
  // 「非过账态行为不变」是 task 的硬要求,而每张普通单走的都是这条路 ——
  // 只断言 Case 4 的话,else 分支里悄悄少发一个 date 也照样全绿。
  doc.getElementById('noteTextarea').value = '新备注';
  doc.getElementById(page.counterpart).value = '测试客户';
  if (page.name !== 'loading') {
    // 装柜页没有 noteDateInput,别去引用它
    doc.getElementById('noteDateInput').value = '2026-12-02';
  }
  window.__lastFetch = null;
  window.saveNote();
  const body5 = window.__lastFetch ? window.__lastFetch.body : {};
  const keys5 = Object.keys(body5).sort().join(',');
  check(keys5 === page.nonPostedKeys.slice().sort().join(','),
    `${page.name}: 非过账单必须提交 {${page.nonPostedKeys.join(', ')}},实际 ${JSON.stringify(body5)}`);
}

if (errors.length) {
  console.error('❌ stock_posted_note_check 失败:');
  errors.forEach(e => console.error('   ' + e));
  process.exit(1);
}
console.log('✅ stock_posted_note_check 通过（三页 × 5 case）');
