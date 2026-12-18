// 契约测试：入库/装柜 AI 批量添加组共享模块 static/js/ai_batch_add.js
// 跑法: node tests/ai_batch_add_contract.js
// 验：① 两页全局函数挂载 ② 配置注入差异（组属性/行构造器/汇总/缓存）③ 批量添加请求与写回 ④ 徽章与 recordInfo 行为
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

const MODULE = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'ai_batch_add.js'), 'utf8');

const CONFIGS = {
  inbound: {
    groupAttr: 'data-order-id',
    buildRow: 'inbound',
    bindAfterAdd: true,
    recalc: 'inbound',
    recordInfoSelector: '.record-table tr[data-record-id]',
    cacheRecordInfo: true
  },
  loading: {
    groupAttr: 'data-order-pk',
    buildRow: 'loading',
    bindAfterAdd: false,
    recalc: 'loading',
    recordInfoSelector: '.loading-page .record-table tr[data-record-id]',
    cacheRecordInfo: false
  }
};

let failures = 0;
function assert(cond, msg) {
  if (cond) console.log('  PASS', msg);
  else { console.log('  FAIL', msg); failures++; }
}

function setup(page) {
  const cfg = CONFIGS[page];
  const api = page === 'inbound' ? '/api/v1/inbound-orders' : '/api/v1/loading-orders';
  const dom = new JSDOM('<!DOCTYPE html><body></body>', { url: 'http://localhost/', runScripts: 'dangerously' });
  const w = dom.window;

  const bootstrap = `
    window.__calls = [];
    window.__push = function(x){ window.__calls.push(x); };
    window.pageToast = function(m,t){ __push(['toast', m, t]); };
    window.showLoading = function(m){ __push(['loading', m]); };
    window.hideLoading = function(){ __push(['hide']); };
    window.closeSmartFill = function(){ __push(['close']); };
    window.updateOrderDocNumber = function(){ __push(['doc']); };
    window.insertAiImage = function(d,g){ __push(['img', d.success, g ? g.getAttribute('data-order-id') || g.getAttribute('data-order-pk') : null]); };
    window.notifyImportValidation = function(v){ __push(['validation', v]); };
    window.buildInboundRecordRow = function(item, orderPk, tbody){ __push(['buildInbound', item.product_name, orderPk, !!tbody]); var tr=document.createElement('tr'); tr.setAttribute('data-record-id','new-i'); return tr; };
    window.buildLoadingRecordRow = function(item, tbody){ __push(['buildLoading', item.product_name, arguments.length, !!tbody]); var tr=document.createElement('tr'); tr.setAttribute('data-record-id','new-l'); return tr; };
    window.bindRecordImageButtons = function(){ __push(['bindImgs']); };
    window.recalcInboundSummary = function(g){ __push(['recalcInbound', g.getAttribute('data-order-id')]); };
    window.recalcLoadingSummary = function(g){ __push(['recalcLoading', g.getAttribute('data-order-pk')]); };
    window._smartAddApi = '${api}';
    window._smartFillOrderPk = 123;
    window._smartFillOrderId = 456;
    window._smartAiImageFile = null;
    window.__nextResponse = { success: true, records: [{id:9, product_name:'P', specification:'S', quantity:'1', unit:'件', remark:''}], validation: {ok:true} };
    window.fetch = function(url, opt){
      __push(['fetch', url, opt && opt.method || 'GET', opt && opt.body ? String(opt.body) : null]);
      var payload = url.indexOf('/images') >= 0
        ? { success: true, image: { path: 'x.png' } }
        : window.__nextResponse;
      return Promise.resolve({ json: function(){ return Promise.resolve(payload); } });
    };
    ${MODULE}
  `;
  const s = w.document.createElement('script');
  s.textContent = bootstrap;
  w.document.body.appendChild(s);

  const cfgScript = w.document.createElement('script');
  // 函数无法 JSON.stringify，按页面逐字注入（与模板内的 AI_BATCH_CFG 同构）
  cfgScript.textContent = `
    window.AI_BATCH_CFG = {
      groupAttr: '${cfg.groupAttr}',
      buildRow: function(item, orderPk, tbody) {
        return ${cfg.buildRow === 'inbound'
          ? 'window.buildInboundRecordRow(item, orderPk, tbody)'
          : 'window.buildLoadingRecordRow(item, tbody)'};
      },
      ${cfg.bindAfterAdd ? "bindAfterAdd: function() { window.bindRecordImageButtons(); }," : ''}
      recalcSummary: function(dateGroup) { window.recalc${cfg.recalc === 'inbound' ? 'Inbound' : 'Loading'}Summary(dateGroup); },
      recordInfoSelector: '${cfg.recordInfoSelector}',
      cacheRecordInfo: ${cfg.cacheRecordInfo}
    };
  `;
  w.document.body.appendChild(cfgScript);

  const group = w.document.createElement('div');
  group.className = 'date-group';
  group.setAttribute(cfg.groupAttr, '456');
  group.innerHTML = '<table class="record-table"><tbody></tbody></table>';
  w.document.body.appendChild(group);

  return { w, cfg, dom };
}

function seedRows(w) {
  w.document.getElementById('aiResultBody')?.remove();
  const tbody = w.document.createElement('tbody');
  tbody.id = 'aiResultBody';
  const row = w.document.createElement('tr');
  ['product_name', 'specification', 'quantity', 'unit', 'remark'].forEach(function(f) {
    const td = w.document.createElement('td');
    const input = w.document.createElement('input');
    input.setAttribute('data-field', f);
    input.value = {product_name:' 新款 ', specification:' S ', quantity:' 2 ', unit:'件', remark:' r '}[f];
    td.appendChild(input); row.appendChild(td);
  });
  tbody.appendChild(row);
  w.document.body.appendChild(tbody);
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

(async function run() {
  for (const page of ['inbound', 'loading']) {
    console.log('\n[' + page + ']');
    const { w, cfg } = setup(page);
    const api = page === 'inbound' ? '/api/v1/inbound-orders' : '/api/v1/loading-orders';

    // 1. 全局名挂载 + 覆盖共享模板默认实现
    ['syncVerifiedBadge', 'submitAiResults', 'buildRecordInfoMap', 'findRecordInfoById'].forEach(function(name) {
      assert(typeof w[name] === 'function', name + ' 已挂到 window');
    });
    const src = String(w.submitAiResults);
    assert(src.indexOf('cfg().groupAttr') >= 0, 'submitAiResults 来自共享模块（非共享模板默认实现）');

    // 2. 配置绑定（惰性读取，调用时才解析）
    assert(w.AI_BATCH_CFG.groupAttr === cfg.groupAttr, 'groupAttr = ' + cfg.groupAttr);
    assert(w.AI_BATCH_CFG.recordInfoSelector === cfg.recordInfoSelector, 'recordInfoSelector 正确');
    assert(w.AI_BATCH_CFG.cacheRecordInfo === cfg.cacheRecordInfo, 'cacheRecordInfo 正确');

    // 3. 无有效行 / 缺单号守卫
    w.__calls.length = 0;
    w.submitAiResults();
    assert(w.__calls.some(c => c[0] === 'toast' && c[1] === '没有有效的数据可添加'), '空行提示且不发请求');
    assert(!w.__calls.some(c => c[0] === 'fetch'), '空行不发 fetch');

    w._smartFillOrderPk = null;
    w.submitAiResults();
    assert(w.__calls.some(c => c[1] === '缺少订单信息'), '缺少订单信息时提示');
    w._smartFillOrderPk = 123;
    w.__calls.length = 0;

    // 4. 批量添加主路径
    seedRows(w);
    w.submitAiResults();
    await sleep(30);
    const fetchCall = w.__calls.find(c => c[0] === 'fetch' && c[1].indexOf('/records/batch') >= 0);
    assert(!!fetchCall, '发出 records/batch 请求');
    assert(fetchCall && fetchCall[1] === api + '/123/records/batch', 'URL 走 _smartAddApi');
    assert(fetchCall && fetchCall[3] === JSON.stringify({records:[{product_name:'新款', specification:'S', quantity:'2', unit:'件', remark:'r'}]}),
      'payload 为 {records:[...]}，字段 trim 正确');
    if (page === 'inbound') {
      assert(w.__calls.some(c => c[0] === 'buildInbound' && c[2] === 456), '入库行构造器收到 (item, orderPk, tbody)');
      assert(w.__calls.some(c => c[0] === 'bindImgs'), '入库追加后绑定图片按钮');
      assert(w.__calls.some(c => c[0] === 'recalcInbound' && c[1] === '456'), '入库汇总按 data-order-id 定位');
    } else {
      assert(w.__calls.some(c => c[0] === 'buildLoading' && c[2] === 2), '装柜行构造器收到 2 个参数');
      assert(!w.__calls.some(c => c[0] === 'bindImgs'), '装柜追加后不绑定图片按钮（与抽出前一致）');
      assert(w.__calls.some(c => c[0] === 'recalcLoading' && c[1] === '456'), '装柜汇总按 data-order-pk 定位');
    }
    assert(w.__calls.some(c => c[0] === 'doc') && w.__calls.some(c => c[0] === 'close'), '成功后刷新单号并关闭弹框');
    assert(w.__calls.some(c => c[0] === 'validation' && c[1] && c[1].ok === true), 'validation 通知透传');
    const tbody = w.document.querySelector('.date-group .record-table tbody');
    assert(tbody.children.length === 1 && tbody.children[0].getAttribute('data-record-id') === (page === 'inbound' ? 'new-i' : 'new-l'), '返回记录写入对应 tbody');

    // 5. 图片上传分支
    w.__calls.length = 0;
    w._smartAiImageFile = 'fake-file';
    w.submitAiResults();
    await sleep(30);
    assert(w.__calls.some(c => c[0] === 'fetch' && c[1] === api + '/123/images' && c[2] === 'POST'), '先上传图片到 /images');
    assert(w.__calls.some(c => c[0] === 'fetch' && c[1].indexOf('/records/batch') >= 0), '上传后仍发批量添加');
    assert(w.__calls.some(c => c[0] === 'img' && c[2] === '456'), '图片插入传入正确 dateGroup');
    w._smartAiImageFile = null;

    // 6. syncVerifiedBadge
    const tr = w.document.createElement('tr');
    tr.innerHTML = '<td class="actions-cell"><span class="placement-badge">P</span></td>';
    w.syncVerifiedBadge(tr, 1);
    const badge = tr.querySelector('.verified-badge');
    assert(!!badge && badge.textContent === '✓ 已核查' && badge.className.indexOf('lock-show') >= 0, '新增已核查徽章');
    assert(tr.querySelector('td.actions-cell').firstChild === badge, '徽章插在点数徽章之前');
    w.syncVerifiedBadge(tr, 1);
    assert(tr.querySelectorAll('.verified-badge').length === 1, '重复调用不产生第二个徽章');
    w.syncVerifiedBadge(tr, 0);
    assert(!tr.querySelector('.verified-badge'), 'verified=0 移除徽章');

    // 7. recordInfo map：选择器 + 缓存差异
    const scope = w.document.createElement('div');
    if (page === 'loading') scope.className = 'loading-page';
    scope.innerHTML = '<table class="record-table"><tbody>'
      + '<tr data-record-id="7"><td class="product-name-cell"> P7 </td><td class="spec-cell"> S7 </td></tr>'
      + '</tbody></table>';
    w.document.body.appendChild(scope);
    w._recordInfoMap = null;
    const map = w.buildRecordInfoMap();
    assert(map['7'] && map['7'].product_name === 'P7' && map['7'].specification === 'S7', 'recordInfo 映射字段正确');
    if (page === 'loading') {
      const outside = w.document.createElement('table');
      outside.className = 'record-table';
      outside.innerHTML = '<tbody><tr data-record-id="8"><td class="product-name-cell">OUT</td></tr></tbody>';
      w.document.body.appendChild(outside);
      assert(!w.buildRecordInfoMap()['8'], '装柜选择器限定 .loading-page，排除页外行');
    }
    w._recordInfoMap = null;
    w.findRecordInfoById('7');
    assert(page === 'loading' ? w._recordInfoMap === null : !!w._recordInfoMap,
      page === 'loading' ? '装柜不写回 _recordInfoMap（惰性读取）' : '入库写回 _recordInfoMap 缓存');

    w.close();
  }

  console.log('\n' + (failures ? 'FAIL ' + failures + ' 项' : 'ALL PASS'));
  process.exit(failures ? 1 : 0);
})().catch(function(e) { console.error(e); process.exit(2); });
