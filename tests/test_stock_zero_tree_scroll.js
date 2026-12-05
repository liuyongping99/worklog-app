// 归零页 · 分类树滚动位置保持 的回归测试
// 跑法: node tests/test_stock_zero_tree_scroll.js
//
// 背景:分类节点是整页 GET 跳转,重载后 .stkz-side(overflow:auto)的
// scrollTop 会被浏览器重置为 0,树弹回根节点顶部。修法是在离开前把
// 「目标 URL + 侧栏位置」写进 sessionStorage,新页面 URL 精确匹配才还原。
//
// 本测试直接执行模板里的内联脚本(把两处 tojson 换成常量),不依赖 Flask。

const { JSDOM, VirtualConsole } = require('jsdom');
const fs = require('fs');
const path = require('path');

const tplPath = path.join(__dirname, '..', 'templates', 'stock-zero.html');
const tpl = fs.readFileSync(tplPath, 'utf8');

let failed = 0;
function check(name, cond, extra) {
  console.log((cond ? '✅ ' : '❌ ') + name + (extra !== undefined ? '  ' + extra : ''));
  if (!cond) failed++;
}

// ── 静态检查 ──────────────────────────────────────────────────────
check('侧栏容器带 id=stkzSide', /<aside class="stkz-side" id="stkzSide">/.test(tpl));

const m = tpl.match(/<script>([\s\S]*?)<\/script>/);
if (!m) { console.error('❌ 模板里找不到 <script> 块'); process.exit(1); }
const script = m[1]
  .replace(/\{\{\s*\(warehouse\.id if warehouse else 1\)\s*\|\s*tojson\s*\}\}/, '1')
  .replace(/\{\{\s*preselected\s*\|\s*tojson\s*\}\}/, '[]');

check('内联脚本里的 Jinja 已全部替换', !/\{\{/.test(script));
try { new Function(script); check('内联脚本语法通过', true); }
catch (e) { check('内联脚本语法通过', false, e.message); }
check('使用 sessionStorage 记忆位置', /sessionStorage\.setItem/.test(script));
check('带目标 URL 精确匹配', /rec\.href === urlNow\(\)/.test(script));

const PAGE = '/stock-zero?category_id=139&page=1';

function build(opts) {
  opts = opts || {};
  const html = `<!DOCTYPE html><html><body>
    <aside class="stkz-side" id="stkzSide">
      <ul class="stkz-tree">
        <li><a href="/stock-zero?category_id=&page=1">全部</a></li>
        <li><a href="/stock-zero?category_id=139&page=1" class="active">A类</a></li>
        <li><a href="/stock-zero?category_id=200&page=1">B类</a></li>
      </ul>
    </aside>
    <form method="get" id="searchForm">
      <input type="hidden" name="category_id" value="139">
      <input type="text" name="q" value="abc">
      <button type="submit">搜索</button>
    </form>
    <span id="selCount">0</span>
    <button id="zeroBtn" disabled></button>
    <input type="checkbox" id="pickAll">
    <div id="toast"></div><div id="zeroModal"></div><div id="zeroWarn"></div>
    <button id="modalBtn"></button><tbody id="modalBody"></tbody>
    <span id="modalCount"></span><input id="zeroReason">
  </body></html>`;
  // 吞掉 jsdom 未实现 navigation / scrollTo 的噪音日志
  const vc = new VirtualConsole();
  const dom = new JSDOM(html, {
    url: 'http://localhost:5050' + (opts.url || PAGE),
    runScripts: 'outside-only',
    virtualConsole: vc,
    pretendToBeVisual: true
  });
  const w = dom.window;
  w.scrollTo = function (x, y) { w.__lastScrollTo = y; };
  if (opts.saved !== undefined) {
    w.sessionStorage.setItem('worklog.stockZero.scroll', JSON.stringify(opts.saved));
  }
  if (opts.rects) {
    const zero = { top: 0, bottom: 0, left: 0, right: 0, width: 0, height: 0 };
    w.Element.prototype.getBoundingClientRect = function () {
      return opts.rects(this) || zero;
    };
  }
  w.eval(script);
  return { dom, w, side: w.document.getElementById('stkzSide') };
}

// ── ① URL 精确匹配 → 还原侧栏位置 ─────────────────────────────────
{
  const { w, side } = build({ saved: { href: PAGE, side: 420, win: 0 } });
  check('命中存档时还原 side.scrollTop', side.scrollTop === 420, '实际=' + side.scrollTop);
  w.close();
}

// ── ② URL 不匹配 → 不套用上一次的残留位置 ────────────────────────
{
  const { w, side } = build({
    saved: { href: '/stock-zero?category_id=1&page=1', side: 420, win: 0 }
  });
  check('URL 不匹配时不套用旧位置', side.scrollTop === 0, '实际=' + side.scrollTop);
  w.close();
}

// ── ③ 点击分类节点 → 用「目标 URL」记录当前位置 ───────────────────
{
  const { w, side } = build();
  side.scrollTop = 333;
  const link = w.document.querySelector('a[href*="category_id=200"]');
  link.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
  const rec = JSON.parse(w.sessionStorage.getItem('worklog.stockZero.scroll') || 'null');
  check('点击分类写入目标 URL', !!rec && rec.href === '/stock-zero?category_id=200&page=1',
        rec ? 'href=' + rec.href : '(无记录)');
  check('点击分类写入当前 scrollTop', !!rec && rec.side === 333,
        rec ? 'side=' + rec.side : '');
  w.close();
}

// ── ④ 非本页链接(去库存页)不应写入 ───────────────────────────────
{
  const { w, side } = build();
  side.scrollTop = 100;
  const a = w.document.createElement('a');
  a.href = '/stock?category_id=139';
  a.textContent = '去库存页';
  w.document.body.appendChild(a);
  a.dispatchEvent(new w.MouseEvent('click', { bubbles: true, cancelable: true }));
  check('跳去别的页面不写记录', w.sessionStorage.getItem('worklog.stockZero.scroll') === null);
  w.close();
}

// ── ⑤ GET 表单提交 → 用序列化后的目标 URL 记录 ────────────────────
{
  const { w, side } = build();
  side.scrollTop = 55;
  const f = w.document.getElementById('searchForm');
  f.dispatchEvent(new w.Event('submit', { bubbles: true, cancelable: true }));
  const rec = JSON.parse(w.sessionStorage.getItem('worklog.stockZero.scroll') || 'null');
  check('表单提交写入序列化 URL',
        !!rec && rec.href === '/stock-zero?category_id=139&q=abc',
        rec ? 'href=' + rec.href : '(无记录)');
  w.close();
}

// ── ⑥ 首次进入且当前分类在可视区外 → 自动滚到它 ──────────────────
{
  const { w, side } = build({
    rects: function (el) {
      if (el.id === 'stkzSide') return { top: 100, bottom: 500 };
      if (el.classList && el.classList.contains('active')) return { top: 700, bottom: 730 };
      return { top: 0, bottom: 0 };
    }
  });
  check('当前分类在下方时侧栏下滚', side.scrollTop === 238, '实际=' + side.scrollTop);
  w.close();
}

// ── ⑦ window 纵向滚动也一并还原 ───────────────────────────────────
setTimeout(function () {
  const { w } = build({ saved: { href: PAGE, side: 10, win: 250 } });
  setTimeout(function () {
    check('整页 scrollY 也还原', w.__lastScrollTo === 250, '实际=' + w.__lastScrollTo);
    w.close();
    console.log('\n' + (failed ? '❌ 失败 ' + failed + ' 项' : '✅ 全部通过'));
    process.exit(failed ? 1 : 0);
  }, 80);
}, 10);
