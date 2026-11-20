// 验证 /products 商品信息区：表头「序号 + 商品编号」共 10 列，
// 骨架屏 / JS 建行 / 序号重排 全部对齐；并实测加载、新增、编辑、删除后的序号。
// 跑法: node tools/_verify_products_rowno.js
const { JSDOM } = require('jsdom');
const fs = require('fs');
const path = require('path');

const ROOT = path.join(__dirname, '..');
const src = fs.readFileSync(path.join(ROOT, 'templates', 'products.html'), 'utf8');
let failed = 0;
function check(cond, label, extra) {
  console.log((cond ? '  OK   ' : '  FAIL ') + label + (extra ? '  → ' + extra : ''));
  if (!cond) failed++;
}

// 大括号配对抽取完整函数体（与 _verify_inbound_code_column.js 同款）
function extractFunc(s, name) {
  const re = new RegExp('function\\s+' + name + '\\s*\\([^)]*\\)\\s*\\{');
  const m = re.exec(s);
  if (!m) return '';
  let i = m.index + m[0].length, depth = 1;
  while (i < s.length && depth > 0) {
    if (s[i] === '{') depth++;
    else if (s[i] === '}') depth--;
    i++;
  }
  return s.substring(m.index, i);
}

console.log('=== 1. 静态：表头 ===');
const theadMatch = src.match(/<table class="product-table"[\s\S]*?<thead>([\s\S]*?)<\/thead>/);
check(!!theadMatch, '找到 product-table 表头');
const thHtml = theadMatch ? theadMatch[1] : '';
const dom = new JSDOM('<!DOCTYPE html><html><body></body></html>', { runScripts: 'outside-only' });
const { window } = dom;
const { document } = window;
const table = document.createElement('table');
table.className = 'product-table';
table.id = 'productTable';
table.innerHTML = '<thead>' + thHtml + '</thead><tbody id="productTbody"></tbody>';
document.body.appendChild(table);
const ths = Array.from(table.querySelectorAll('thead th')).map(th => th.textContent.trim());
check(ths.length === 10, '表头共 10 列', ths.join(' | '));
check(ths[0] === '序号', '第 1 列是「序号」', ths[0]);
check(ths[1] === '商品编号', '第 2 列是「商品编号」', ths[1]);
check(!ths.includes('编号'), '旧表头「编号」已不存在');
check(table.querySelectorAll('thead th.rowno-col').length === 1, '序号列表头带 rowno-col');

console.log('\n=== 2. 静态：骨架屏 / 建行 / 重排函数 ===');
const skel = src.match(/skel\.innerHTML =[\s\S]*?'<\/div><\/td>';/);
check(!!skel, '找到骨架屏字符串');
if (skel) {
  check(skel[0].includes('colspan="10"'), '骨架屏 colspan=10');
  const n = (skel[0].match(/skeleton-cell/g) || []).length;
  check(n === 10, '骨架屏占位格 10 个（与 10 列一致）', '实际 ' + n);
}
const buildCode = extractFunc(src, 'buildProductRow');
const renumCode = extractFunc(src, 'renumberProductRows');
check(!!buildCode, '抽取 buildProductRow');
check(!!renumCode, '抽取 renumberProductRows');
const tdCount = (buildCode.match(/<td\b/g) || []).length;
check(tdCount === 10, 'buildProductRow 生成 10 个 td', '实际 ' + tdCount);
check(buildCode.includes('<td class="rowno-cell"></td>'), '首个 td 是 rowno-cell 占位');
check(!renumCode.includes('renumberProductRows();'), 'renumberProductRows 内部不递归调用');
// 调用点：加载(2) / 编辑替换(1) / 新增(1) / 删除(1)
const calls = (src.match(/renumberProductRows\(\);/g) || []).length;
check(calls === 5, '5 处调用点（loadProducts / loadAllProducts / 编辑 / 新增 / 删除）', '实际 ' + calls);
check(src.includes('tr.remove(); renumberProductRows();'), '删除后重排序号');

console.log('\n=== 3. 动态：jsdom 实测序号 ===');
window.eval(buildCode + '\n' + renumCode);
const tbody = document.getElementById('productTbody');
const P = (id, code, name) => ({
  product_id: id, product_code: code, product_name: name,
  specification: '1.0黑', model: '', base_unit: '码', aux_unit: '1码',
  stock_quantity: null, aux_quantity: ''
});
const nums = () => Array.from(tbody.querySelectorAll('tr[data-pid]'))
  .map(tr => tr.querySelector('.rowno-cell').textContent.trim());
const cells = tr => Array.from(tr.querySelectorAll('td')).length;

// 3a 初始加载 3 行
[P(101, '020101', '杂胶'), P(102, '020102', '杂胶'), P(103, '020103', '杂胶')]
  .forEach(p => tbody.appendChild(window.buildProductRow(p)));
window.renumberProductRows();
check(nums().join(',') === '1,2,3', '加载 3 行 → 序号 1,2,3', nums().join(','));
check(cells(tbody.querySelector('tr')) === 10, '每行 10 个 td', String(cells(tbody.querySelector('tr'))));
check(tbody.querySelector('tr').querySelectorAll('td')[1].textContent === '020101',
  '第 2 个 td 是商品编号（列未错位）');

// 3b 骨架行不参与编号
const skelTr = document.createElement('tr');
skelTr.className = 'skeleton-row-tr';
skelTr.innerHTML = '<td colspan="10"></td>';
tbody.insertBefore(skelTr, tbody.firstChild);
window.renumberProductRows();
check(nums().join(',') === '1,2,3', '骨架行不参与编号', nums().join(','));
check(skelTr.querySelector('td').textContent === '', '骨架行序号格保持空白');
skelTr.remove();

// 3c 编辑替换中间行 → 序号不变
const mid = tbody.querySelectorAll('tr[data-pid]')[1];
const newMid = window.buildProductRow(P(102, '020102', '杂胶-改名'));
mid.parentNode.replaceChild(newMid, mid);
window.renumberProductRows();
check(nums().join(',') === '1,2,3', '编辑替换中间行 → 序号仍 1,2,3', nums().join(','));
check(newMid.querySelectorAll('td')[2].textContent === '杂胶-改名', '编辑后品名在第 3 列');

// 3d 追加新行 → 序号连续
tbody.appendChild(window.buildProductRow(P(104, '020104', '新品')));
window.renumberProductRows();
check(nums().join(',') === '1,2,3,4', '新增行 → 序号 1,2,3,4', nums().join(','));

// 3e 删除第 2 行 → 序号重排无跳号
tbody.querySelectorAll('tr[data-pid]')[1].remove();
window.renumberProductRows();
check(nums().join(',') === '1,2,3', '删除中间行 → 序号重排为 1,2,3（无跳号）', nums().join(','));

// 3f 清空后重新加载 → 从 1 重新开始
tbody.innerHTML = '';
[P(201, '030601', '电油'), P(202, '030602', '电油')]
  .forEach(p => tbody.appendChild(window.buildProductRow(p)));
window.renumberProductRows();
check(nums().join(',') === '1,2', '切换分类重新加载 → 序号从 1 重新开始', nums().join(','));

console.log('\n' + (failed === 0 ? 'ALL PASS' : failed + ' FAILED'));
process.exit(failed === 0 ? 0 : 1);
