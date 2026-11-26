// 诊断:/products 分类树懒加载,节点展开时子节点是否会被重复 append。
// 回归点:回包前双击 -> 曾发两次 fetch、append 两批(10 个)子节点。
// 本脚本从 templates/products.html 直接抽取真实函数与真实 click 监听执行,不手抄逻辑。
// 跑法: node tests/products_category_dup_check.js
const fs = require('fs');
const path = require('path');
const { JSDOM } = require('jsdom');

const tpl = fs.readFileSync(path.join(__dirname, '..', 'templates', 'products.html'), 'utf8');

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
// 抽取真实 click 监听:模板里该监听紧邻其后的 function updateCatCount,直接切片(避免字符串里的花括号干扰配对)
function extractClickHandler(src) {
  const marker = "document.getElementById('categoryTree').addEventListener('click', function(e) {";
  const k = src.indexOf(marker);
  if (k < 0) return '';
  const end = src.indexOf('function updateCatCount', k);
  if (end < 0) return '';
  return src.substring(k, end);
}

const CHILDREN = [
  { id: 179, category_name: '卷装海绵329（加密）', level: 4, has_children: false },
  { id: 180, category_name: '卷装海绵324（中密）', level: 4, has_children: false },
  { id: 181, category_name: '卷装海绵330（高弹）', level: 4, has_children: false },
  { id: 182, category_name: '称斤高弹海绵', level: 4, has_children: false },
  { id: 183, category_name: '特规海绵', level: 4, has_children: false },
];
const TREE_HTML =
  '<li><div class="node" data-cat-id="59" data-level="3" data-has-children="1">' +
  '<span class="toggle"></span><span class="name">海绵</span><span class="lazy-badge">+</span></div>' +
  '<ul style="display:none;"></ul></li>';

const fnEsc = extractFunc(tpl, 'esc');
const fnToggle = extractFunc(tpl, '_toggleNode');
const fnRender = extractFunc(tpl, '_renderCategoryChildren');
const clickHandler = extractClickHandler(tpl);
if (!fnEsc || !fnToggle || !fnRender || !clickHandler) {
  console.error('FATAL: 无法从模板抽取函数/监听,模板结构可能变了'); process.exit(2);
}
console.log('抽取: esc=%d _toggleNode=%d _renderCategoryChildren=%d clickHandler=%d',
  fnEsc.length, fnToggle.length, fnRender.length, clickHandler.length);
console.log('模板含 _loadingChildren 声明:', /var\s+_loadingChildren\s*=\s*\{\}/.test(tpl));
console.log('click 监听含在途分支:', /_loadingChildren\[catId\]/.test(clickHandler));

// 建一个可复用场景:用 new Function 隔离作用域,注入可控 fetch
function makeScenario() {
  const dom = new JSDOM('<!DOCTYPE html><html><body><ul class="tree" id="categoryTree"></ul></body></html>',
    { url: 'http://localhost:5050/products' });
  const w = dom.window;
  w.document.getElementById('categoryTree').innerHTML = TREE_HTML;
  const state = { fetchCount: 0, pending: [] };
  w.fetch = function () {
    state.fetchCount++;
    return new Promise(function (resolve) {
      state.pending.push(function () {
        resolve({ json: function () { return Promise.resolve({ success: true, children: CHILDREN }); } });
      });
    });
  };
  const setup = new Function('window', 'document', 'fetch', `
    var _loadedChildren = {};
    var _loadingChildren = {};
    var _treeUlSnapshot = null;
    var ICON_EDIT = '', ICON_TRASH = '';
    function selectAllProducts() {}
    function selectCategory() {}
    function updateCatCount() {}
    ${fnEsc}
    ${fnToggle}
    ${fnRender}
    ${clickHandler}
  `);
  setup(w, w.document, w.fetch);
  const node = w.document.querySelector('.node');
  return {
    w: w, state: state, node: node,
    ul: node.parentElement.querySelector(':scope > ul'),
    click: function () {
      node.querySelector('.toggle').dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
    },
    flush: function () { state.pending.forEach(function (f) { f(); }); },
  };
}

function names(s) { return Array.from(s.ul.querySelectorAll('.name')).map(function (x) { return x.textContent; }); }
function assert(cond, msg) { if (!cond) { console.error('FAIL:', msg); process.exitCode = 1; } else { console.log('PASS:', msg); } }

(async function () {
  // 场景 A:单击一次
  const a = makeScenario();
  a.click();
  console.log('A 回包前: fetch=%d children=%d display=%s', a.state.fetchCount, a.ul.children.length, a.ul.style.display);
  a.flush();
  await new Promise(function (r) { setImmediate(r); });
  console.log('A 回包后: fetch=%d children=%d', a.state.fetchCount, a.ul.children.length);
  assert(a.state.fetchCount === 1, '单击只发 1 次请求');
  assert(a.ul.children.length === 5, '单击只有 5 个子节点');
  assert(new Set(names(a)).size === 5, '单击 5 个名称互不重复');

  // 场景 B:回包前双击(原 bug 复现路径)
  const b = makeScenario();
  b.click(); b.click();
  console.log('B 回包前: fetch=%d children=%d display=%s', b.state.fetchCount, b.ul.children.length, b.ul.style.display);
  b.flush();
  await new Promise(function (r) { setImmediate(r); });
  console.log('B 回包后: fetch=%d children=%d', b.state.fetchCount, b.ul.children.length);
  console.log('B names:', JSON.stringify(names(b)));
  assert(b.state.fetchCount === 1, '双击只发 1 次请求(加锁后)');
  assert(b.ul.children.length === 5, '双击仍只有 5 个子节点不再重复');
  assert(new Set(names(b)).size === 5, '双击 5 个名称互不重复');

  // 场景 C:失败后允许重试(锁释放)——核验模板 catch 分支源码
  const okCatch = /\.catch\(function\(\)\s*\{\s*\n?\s*_loadingChildren\[catId\]\s*=\s*false/.test(tpl);
  assert(okCatch, 'catch 分支释放加载锁,允许失败重试');

  console.log(process.exitCode ? '=== RESULT: FAIL ===' : '=== RESULT: ALL PASS ===');
})();
