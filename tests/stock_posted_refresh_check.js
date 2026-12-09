// stock_posted_refresh_check — 钉住 refreshStockBadges() 会回写 data-posted
//
// 背景:2026-12-07 评审指出 —— group 根节点的 data-posted 只在服务端渲染时写一次,
// refreshStockBadges() 以前只刷徽章 / post-required / 过账冲销按钮,**从不碰 data-posted**。
// 后果:过账/扣减后 📝备注 / 📷订单图 一直藏着直到 F5;冲销后更糟 —— 一直亮着,
// 点下去被后端 403 挡(不是账务风险,但会误导用户)。
//
// 这个脚本从 **真实的** templates/_stock_posting_modal.html 里把 refreshStockBadges
// 函数体抠出来,在 jsdom 里配 stub 跑一遍,断言 data-posted 被写成 '1' / '0'。
// ⚠️ 不是复制一份逻辑 —— 抠的是线上那份源码,所以模板里把那一行删掉这个脚本必红。
//
// 跑法: node tests/stock_posted_refresh_check.js
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

const MODAL = path.join(__dirname, '..', 'templates', '_stock_posting_modal.html');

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

const src = fs.readFileSync(MODAL, 'utf8');
const fnSrc = extractFunc(src, 'refreshStockBadges');
check(!!fnSrc, '在 _stock_posting_modal.html 里找不到 refreshStockBadges()');

// ── 跑一个 case:给定服务端返回的 has_live_posting,看 data-posted 变成什么 ──
async function runCase(label, serverPayload, initialPosted) {
  const dom = new JSDOM(
    '<div class="date-group" data-order-id="1602" data-locked="1" data-posted="' +
      initialPosted + '">' +
      '<div class="stock-badge-area"></div>' +
      '<button class="stock-post-btn" disabled>📤 扣减</button>' +
      '<button class="stock-reverse-btn">↩ 冲销</button>' +
      '</div>',
    { runScripts: 'outside-only', url: 'http://127.0.0.1:5051/loading-orders' }
  );
  const win = dom.window;

  // stub:模板里 refreshStockBadges 依赖的四个外部符号 + fetch
  win.STOCK_BIZ = { sign: -1, doneWord: '扣减' };
  win._spApi = function (oid, action) { return '/api/v1/loading-orders/' + oid + '/' + action; };
  win._spFindGroup = function (oid) {
    return win.document.querySelector('.date-group[data-order-id="' + oid + '"]');
  };
  win._spBadgesHtml = function () { return '<span>stub</span>'; };
  win._spRefreshNeedPostBadge = function () {};
  let fetched = null;
  win.fetch = function (url) {
    fetched = url;
    return Promise.resolve({ json: function () { return Promise.resolve(serverPayload); } });
  };

  win.eval(fnSrc);
  win.refreshStockBadges('1602');
  // 等两个 then 链跑完
  await new Promise(function (r) { setTimeout(r, 30); });

  const dg = win.document.querySelector('.date-group[data-order-id="1602"]');
  return { label: label, fetched: fetched, posted: dg.getAttribute('data-posted') };
}

(async function main() {
  // case 1 · 过账/扣减成功 → data-posted 必须从 '0' 变 '1'(📝/📷 立刻出现)
  let r = await runCase('过账后', {
    success: true, has_live_posting: true, can_reverse: true,
    can_post: false, needs_posting: false,
  }, '0');
  check(r.fetched === '/api/v1/loading-orders/1602/stock-status',
        'refreshStockBadges 应调单笔 stock-status 端点,实际: ' + r.fetched);
  check(r.posted === '1',
        '过账后 data-posted 应为 "1"(📝/📷 应立即可见),实际: ' + r.posted);

  // case 2 · 冲销后 → data-posted 必须从 '1' 变 '0'(否则按钮亮着但后端 403)
  r = await runCase('冲销后', {
    success: true, has_live_posting: false, can_reverse: false,
    can_post: true, needs_posting: true,
  }, '1');
  check(r.posted === '0',
        '冲销后 data-posted 应为 "0"(否则 📝/📷 亮着但后端会 403),实际: ' + r.posted);

  // case 3 · ⚠️ 判据必须是 has_live_posting,**不许拿 can_reverse 顶替**
  //   故意让两者不同值:has_live_posting=true / can_reverse=false
  //   → data-posted 必须跟 has_live_posting 走。
  //   (Global Constraint 2 + 批量版 docstring 明令禁止用 can_reverse 顶替;
  //    若哪天有人把模板改成 `d.can_reverse ? '1' : '0'`,这条立刻红。)
  r = await runCase('判据必须是 has_live_posting', {
    success: true, has_live_posting: true, can_reverse: false,
    can_post: false, needs_posting: false,
  }, '0');
  check(r.posted === '1',
        'data-posted 必须跟 has_live_posting 走(此处 can_reverse=false 但 has_live_posting=true),' +
        '实际: ' + r.posted + ' —— 模板可能误用了 can_reverse');

  // case 4 · d.success=false → 不许动 data-posted(失败时不能把按钮放出来)
  r = await runCase('success=false', {
    success: false, has_live_posting: true, can_reverse: true,
  }, '0');
  check(r.posted === '0',
        'd.success=false 时不应改 data-posted,实际: ' + r.posted);

  if (errors.length) {
    console.error('❌ stock_posted_refresh_check 失败:');
    errors.forEach(function (e) { console.error('   - ' + e); });
    process.exit(1);
  }
  console.log('✅ stock_posted_refresh_check 通过');
})();
