// 契约测试：static/js/record_note_modal.js 三页共享行为等价
// 跑法: node tests/record_note_modal_contract.js
// 验 4 件事:① 全局函数挂载 ② openNoteModal 填充 ③ saveNote payload 三页差异 ④ 写回格式
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

const MODULE = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'record_note_modal.js'), 'utf8');

const CFGS = {
  shipping: {
    apiBase: '/api/v1/shipping-orders', groupAttr: 'data-order-id', postedAttr: 'data-posted',
    dateEnabled: true, dateLabel: '出货日期', dateRowPrefix: '📅 ',
    customerLabel: '客户', customerRequired: true, dateRequired: true,
    customerPayload: 'customer', customerResponse: 'customer', customerSelector: '.group-customer',
    customerCreate: false, numSelector: '.group-num', numPrefix: '第', numSuffix: '单',
    bindNoteButtons: false
  },
  inbound: {
    apiBase: '/api/v1/inbound-orders', groupAttr: 'data-order-id', postedAttr: 'data-posted',
    dateEnabled: true, dateLabel: '入库日期', dateRowPrefix: '',
    customerLabel: '供应商', customerRequired: true, dateRequired: true,
    customerPayload: 'supplier', customerResponse: 'supplier', customerSelector: '.group-supplier',
    customerCreate: false, numSelector: '.group-num', numPrefix: '#', numSuffix: '',
    bindNoteButtons: true
  },
  loading: {
    apiBase: '/api/v1/loading-orders', groupAttr: 'data-order-pk', postedAttr: 'data-posted',
    dateEnabled: true, dateLabel: '装柜日期', dateRowPrefix: '',
    customerLabel: '客户', customerRequired: false, dateRequired: true,
    customerPayload: 'customer', customerResponse: 'customer', customerSelector: '.group-customer',
    customerCreate: true, numSelector: '.order-num', numPrefix: '订单 #', numSuffix: '',
    bindNoteButtons: true
  }
};

let failures = 0;
function assert(cond, msg) {
  if (cond) { console.log('  PASS', msg); }
  else { console.log('  FAIL', msg); failures++; }
}

function setup(page, posted) {
  const cfg = CFGS[page];
  const gid = '1234';
  const dateHtml = cfg.dateEnabled ? '<input type="date" id="noteDateInput">' : '';
  const custCls = cfg.customerSelector.replace('.', '');
  const numCls = cfg.numSelector.replace('.', '');
  const dom = new JSDOM(`<!DOCTYPE html><body>
    <div class="date-group" ${cfg.groupAttr}="${gid}" data-posted="${posted ? '1' : '0'}">
      <div class="group-header">
        <span class="group-date">${page === 'shipping' ? '📅 ' : ''}2026-12-17</span>
        <span class="${custCls}">原始客户</span>
        <span class="${numCls}">OLD</span>
      </div>
      <table class="record-table"><tbody></tbody></table>
    </div>
    <button class="note-btn" data-pk="${gid}" data-note="">备注</button>
    <div class="note-modal" id="noteModal">
      <h3 id="noteModalTitle"></h3><p id="noteModalOrderInfo"></p>
      ${dateHtml}
      <input type="text" id="noteCustomerInput">
      <textarea id="noteTextarea"></textarea>
    </div>
  </body>`, { url: 'http://localhost/', runScripts: 'dangerously' });
  const w = dom.window;
  // 先注入配置 + fetch/pageToast 打桩，再执行模块 —— 全部用 <script> 标签走真实浏览器路径
  const bootstrap = `
    window.RECORD_NOTE_CFG = ${JSON.stringify(cfg)};
    window.__captured = null;
    window.fetch = function(url, opts) {
      window.__captured = { url: url, opts: opts, payload: JSON.parse(opts.body) };
      // ③ 阶段只验 payload：响应不带 customer/date/order_num，避免触发写回干扰。
      //    写回格式在 ④ 阶段单独直接调用 updateXxxRow 验证。
      return Promise.resolve({ json: function() {
        return Promise.resolve({ success: true });
      }});
    };
    window.pageToast = function(){};
    ${MODULE}
  `;
  const s = w.document.createElement('script');
  s.textContent = bootstrap;
  w.document.body.appendChild(s);
  return { w, cfg, gid };
}

async function run() {
  console.log('=== ① 全局函数挂载 ===');
  const { w } = setup('shipping', false);
  ['openNoteModal','closeNoteModal','clearNote','saveNote','updateNoteRow','updateNoteBtn',
   'updateCustomerRow','updateDateRow','updateOrderNumRow','bindNoteButtons'].forEach(fn =>
    assert(typeof w[fn] === 'function', '全局函数 ' + fn));

  console.log('=== ② openNoteModal 填充（出货：日期剥前缀）===');
  w.openNoteModal('1234', '📅 2026-12-17', '张三', '旧备注');
  assert(w.document.getElementById('noteTextarea').value === '旧备注', '备注填充');
  assert(w.document.getElementById('noteCustomerInput').value === '张三', '客户填充');
  assert(w.document.getElementById('noteDateInput').value === '2026-12-17', '日期剥📅前缀');
  assert(w.document.getElementById('noteModal').classList.contains('show'), '弹框显示');

  console.log('=== ③ saveNote payload 三页差异 ===');
  // 出货未过账：customer + date
  let s = setup('shipping', false);
  s.w.openNoteModal('1234', '📅 2026-12-17', '张三', 'n');
  s.w.document.getElementById('noteTextarea').value = '新备注';
  s.w.document.getElementById('noteDateInput').value = '2026-12-18';
  s.w.saveNote();
  await new Promise(r => setTimeout(r, 10));
  assert(s.w.__captured.url === '/api/v1/shipping-orders/1234', '出货 API URL');
  assert(s.w.__captured.payload.customer === '张三', '出货 payload customer');
  assert(s.w.__captured.payload.date === '2026-12-18', '出货 payload date');

  // 出货过账态：只发 order_note
  s = setup('shipping', true);
  s.w.openNoteModal('1234', '📅 2026-12-17', '张三', 'n');
  s.w.document.getElementById('noteTextarea').value = '只改备注';
  s.w.saveNote();
  await new Promise(r => setTimeout(r, 10));
  assert(JSON.stringify(s.w.__captured.payload) === '{"order_note":"只改备注"}', '出货过账态只发 order_note');

  // 入库未过账：supplier + date
  s = setup('inbound', false);
  s.w.openNoteModal('1234', '2026-12-17', '李四供应商', 'n');
  s.w.document.getElementById('noteTextarea').value = '新备注';
  s.w.document.getElementById('noteDateInput').value = '2026-12-18';
  s.w.saveNote();
  await new Promise(r => setTimeout(r, 10));
  assert(s.w.__captured.payload.supplier === '李四供应商', '入库 payload supplier');
  assert(s.w.__captured.payload.date === '2026-12-18', '入库 payload date');
  assert(s.w.__captured.payload.customer === undefined, '入库不发 customer 字段');

  // 装柜未过账、客户为空但带日期：customer 必带空串（否则后端漏更新 date）
  s = setup('loading', false);
  s.w.openNoteModal('1234', '2026-12-17', '', 'n');
  s.w.document.getElementById('noteTextarea').value = '新备注';
  s.w.document.getElementById('noteDateInput').value = '2026-12-18';
  s.w.saveNote();
  await new Promise(r => setTimeout(r, 10));
  assert(s.w.__captured.payload.customer === '', '装柜客户空 + 日期：仍带 customer 空串');
  assert(s.w.__captured.payload.date === '2026-12-18', '装柜 payload date');
  assert(s.w.__captured.url === '/api/v1/loading-orders/1234', '装柜 API URL');

  // 装柜有客户 + 日期：customer + date 都带
  s = setup('loading', false);
  s.w.openNoteModal('1234', '2026-12-17', '王五', 'n');
  s.w.document.getElementById('noteTextarea').value = '新备注';
  s.w.document.getElementById('noteDateInput').value = '2026-12-18';
  s.w.saveNote();
  await new Promise(r => setTimeout(r, 10));
  assert(s.w.__captured.payload.customer === '王五', '装柜 payload customer');
  assert(s.w.__captured.payload.date === '2026-12-18', '装柜 payload date');

  // 装柜日期必填：清空日期不发请求（dateRequired=true）
  s = setup('loading', false);
  s.w.openNoteModal('1234', '2026-12-17', '王五', 'n');
  s.w.document.getElementById('noteDateInput').value = '';
  s.w.saveNote();
  await new Promise(r => setTimeout(r, 10));
  assert(s.w.__captured === null, '装柜日期为空：拦截不发请求');

  // 装柜过账态：只发 order_note
  s = setup('loading', true);
  s.w.openNoteModal('1234', '2026-12-17', '王五', 'n');
  // 置灰断言必须在 saveNote 之前：saveNote 成功后会 closeNoteModal 重置 disabled
  assert(s.w.document.getElementById('noteDateInput').disabled === true, '装柜过账态日期框置灰');
  s.w.document.getElementById('noteTextarea').value = '只改备注';
  s.w.saveNote();
  await new Promise(r => setTimeout(r, 10));
  assert(JSON.stringify(s.w.__captured.payload) === '{"order_note":"只改备注"}', '装柜过账态只发 order_note');

  console.log('=== ④ 写回格式 ===');
  s = setup('shipping', false);
  s.w.updateDateRow('1234', '2026-12-18');
  assert(s.w.document.querySelector('.group-date').textContent === '📅 2026-12-18', '出货日期写回带📅');
  s.w.updateOrderNumRow('1234', 9);
  assert(s.w.document.querySelector('.group-num').textContent === '第9单', '出货单号 第N单');
  s.w.updateCustomerRow('1234', '新客户');
  assert(s.w.document.querySelector('.group-customer').textContent === '新客户', '出货客户写回');

  s = setup('inbound', false);
  s.w.updateDateRow('1234', '2026-12-18');
  assert(s.w.document.querySelector('.group-date').textContent === '2026-12-18', '入库日期写回无前缀');
  s.w.updateOrderNumRow('1234', 9);
  assert(s.w.document.querySelector('.group-num').textContent === '#9', '入库单号 #N');

  s = setup('loading', false);
  s.w.updateDateRow('1234', '2026-12-18');
  assert(s.w.document.querySelector('.group-date').textContent === '2026-12-18', '装柜日期写回无前缀');
  s.w.updateOrderNumRow('1234', 9);
  assert(s.w.document.querySelector('.order-num').textContent === '订单 #9', '装柜单号 订单 #N');
  // 客户 span 不存在时创建
  s.w.document.querySelector('.group-customer').remove();
  s.w.updateCustomerRow('1234', '新客户');
  assert(s.w.document.querySelector('.group-customer')?.textContent === '新客户', '装柜客户不存在时创建');

  console.log('\n' + (failures === 0 ? 'RESULT: ALL PASS' : `RESULT: ${failures} FAILURES`));
  process.exit(failures === 0 ? 0 : 1);
}
run().catch(e => { console.error('ERROR', e); process.exit(2); });
