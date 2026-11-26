/* jsdom 回归验证：/products 模板的真实渲染 + 前端交互逻辑。
 * 用法: node tools/_verify_products_ui.js <rendered.html> <fixture.json>
 * fixture 由 Flask 真实接口生成，字段与 API 完全一致，不构造假数据。
 */
const fs = require('fs');
const { JSDOM } = require('jsdom');

const htmlPath = process.argv[2];
const dataPath = process.argv[3];
if (!htmlPath || !dataPath) {
    console.error('usage: node _verify_products_ui.js <rendered.html> <fixture.json>');
    process.exit(2);
}
const html = fs.readFileSync(htmlPath, 'utf8');
const data = JSON.parse(fs.readFileSync(dataPath, 'utf8'));

const checks = [];
function assert(cond, msg) {
    if (!cond) throw new Error('FAIL: ' + msg);
    checks.push('PASS: ' + msg);
}

const fetchCalls = [];
const dom = new JSDOM(html, {
    runScripts: 'dangerously',
    url: 'http://localhost:5050/products',
    beforeParse(win) {
        win.fetch = function (url) {
            fetchCalls.push(String(url));
            let payload;
            if (url === '/api/v1/products') {
                payload = data.all;
            } else if (url.indexOf('/api/v1/products?category_id=') === 0) {
                const id = decodeURIComponent(url.split('category_id=')[1]);
                payload = data.cats[id] || { success: true, products: [], warehouse: data.all.warehouse };
            } else if (/\/api\/v1\/product-categories\/\d+\/children/.test(url)) {
                const m = String(url).match(/product-categories\/(\d+)\/children/);
                payload = data.children[m[1]] || { success: true, children: [] };
            } else {
                payload = { success: false, error: 'unexpected url' };
            }
            return Promise.resolve({ ok: true, json: () => Promise.resolve(payload) });
        };
        win.alert = function (m) { win.__lastAlert = String(m); };
        win.confirm = function () { return true; };
        win.showBtnLoading = function () {};
        win.hideBtnLoading = function () {};
    }
});

const win = dom.window;
const doc = win.document;
const $ = (id) => doc.getElementById(id);
const tick = (ms) => new Promise((r) => setTimeout(r, ms || 80));

(async function run() {
    await tick(150);

    const all = data.all.products;
    const tracked = all.filter((p) => p.is_tracking).length;
    const pageSize = 50;
    const expectedPages = Math.ceil(all.length / pageSize);

    // 结构
    const ths = doc.querySelectorAll('#productTable thead th');
    assert(ths.length === 9, 'table header has 9 columns');
    assert(ths[0].textContent.trim() === '序号' && ths[1].textContent.trim() === '商品编号', 'first two headers preserved');
    assert($('productTbody').innerHTML.indexOf('colspan="9"') === -1, 'skeleton rows replaced by real data');
    ['fCode','fName','fCatId','fSpec','fModel','fBarcode','fBaseUnit','fAuxUnit','fConvRate','fCost','fPresetPrice','fStatus'].forEach((id) => {
        assert(!!$(id), 'form field #' + id + ' exists');
    });

    // 初始视图：根节点 = 全部产品
    assert($('catTitle').textContent === '全部产品', 'default view is all products');
    assert(fetchCalls.indexOf('/api/v1/products') >= 0, 'requests /api/v1/products on init');
    let rows = $('productTbody').querySelectorAll('tr[data-pid]');
    assert(rows.length === pageSize, 'first page renders ' + pageSize + ' rows');
    assert(rows[0].querySelectorAll('td').length === 9, 'each row has 9 td');
    assert(rows[0].querySelector('.rowno-cell').textContent === '1', 'first row number = 1');
    assert(rows[rows.length - 1].querySelector('.rowno-cell').textContent === String(pageSize), 'last row number = 50');
    assert(!!rows[0].querySelector('.code-chip'), 'product code rendered as chip');
    assert(!!rows[0].querySelector('.stock-pill'), 'stock rendered as pill');
    assert(!!rows[0].querySelector('.icon-btn'), 'action buttons rendered as icon buttons');

    // 统计口径：直接来自 API 的 products / is_tracking
    assert($('statTotal').textContent === String(all.length), 'statTotal = API products.length (' + all.length + ')');
    assert($('statTracked').textContent === String(tracked), 'statTracked = is_tracking count (' + tracked + ')');
    assert($('statUntracked').textContent === String(all.length - tracked), 'statUntracked = remainder');
    assert($('catPill').textContent === String(all.length), 'toolbar count pill synced');
    assert($('warehouseTag').textContent.indexOf(data.all.warehouse.name) >= 0, 'warehouse tag shows API warehouse name');
    assert($('resultCount').textContent.indexOf('显示 1–50 / 共 ' + all.length + ' 条') >= 0, 'result count shows 1-50 / total');
    assert($('pager').textContent.indexOf('第 1 / ' + expectedPages + ' 页') >= 0, 'pager shows page 1 / ' + expectedPages);

    // 分页：序号延续全局顺序
    win.gotoPage(2);
    rows = $('productTbody').querySelectorAll('tr[data-pid]');
    assert(rows[0].querySelector('.rowno-cell').textContent === '51', 'page 2 starts at row 51');
    assert($('resultCount').textContent.indexOf('显示 51–100') >= 0, 'page 2 range label correct');
    win.gotoPage(1);

    // 表内搜索：纯前端过滤，不发新请求
    const callsBefore = fetchCalls.length;
    const keyword = '正度灰板';
    const expectedHits = all.filter((p) =>
        [p.product_code, p.product_name, p.specification, p.model, p.base_unit, p.aux_unit]
            .some((v) => v != null && String(v).toLowerCase().indexOf(keyword.toLowerCase()) >= 0)).length;
    $('productSearch').value = keyword;
    $('productSearch').dispatchEvent(new win.Event('input', { bubbles: true }));
    await tick(20);
    assert(fetchCalls.length === callsBefore, 'search does not issue new request');
    assert($('resultCount').textContent.indexOf('共 ' + expectedHits + ' 条') >= 0, 'search filters to ' + expectedHits + ' rows');
    assert($('searchClear').classList.contains('show'), 'clear button visible while searching');
    win.clearSearch();
    assert($('resultCount').textContent.indexOf('共 ' + all.length + ' 条') >= 0, 'clearSearch restores full list');

    // 无结果空态
    $('productSearch').value = '__no_such_product__';
    $('productSearch').dispatchEvent(new win.Event('input', { bubbles: true }));
    await tick(20);
    assert($('emptyState').classList.contains('show'), 'empty state shown for no matches');
    assert($('emptyTitle').textContent === '没有匹配的产品', 'empty state uses search wording');
    assert($('productTable').style.display === 'none', 'table hidden when empty');
    win.clearSearch();

    // 分类树搜索（只过滤已加载节点）
    $('catSearch').value = '纸类';
    $('catSearch').dispatchEvent(new win.Event('input', { bubbles: true }));
    await tick(20);
    const visibleNodes = Array.prototype.filter.call(doc.querySelectorAll('#categoryTree .node'), (n) => {
        const li = n.parentElement;
        return li.style.display !== 'none';
    }).map((n) => n.querySelector('.name').textContent);
    assert(visibleNodes.indexOf('纸类') >= 0, 'category filter keeps matching node');
    assert(visibleNodes.indexOf('棉类') < 0, 'category filter hides non-matching node');
    $('catSearch').value = '';
    $('catSearch').dispatchEvent(new win.Event('input', { bubbles: true }));
    await tick(20);
    assert(Array.prototype.every.call(doc.querySelectorAll('#categoryTree li'), (li) => li.style.display !== 'none'),
        'clearing category filter restores all nodes');

    // 点击二级分类 -> 按分类接口加载（纸类 0 条 -> 空态）
    const level2 = doc.querySelector('#categoryTree .node[data-level="2"]');
    level2.click();
    await tick(120);
    assert($('catTitle').textContent === level2.querySelector('.name').textContent, 'category title follows clicked node');
    assert(level2.classList.contains('active'), 'clicked node highlighted');
    const cat2Count = (data.cats[level2.getAttribute('data-cat-id')] || { products: [] }).products.length;
    assert($('statTotal').textContent === String(cat2Count), 'stats follow selected category (' + cat2Count + ')');
    if (cat2Count === 0) {
        assert($('emptyTitle').textContent === '该分类下暂无产品', 'empty category wording correct');
    }

    // 弹窗：打开 / ESC 关闭 / 遮罩点击关闭
    win.openProductModal();
    assert($('productModal').classList.contains('show'), 'add modal opens when category selected');
    assert($('fCatId').value === level2.getAttribute('data-cat-id'), 'modal inherits selected category id');
    doc.dispatchEvent(new win.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    assert(!$('productModal').classList.contains('show'), 'ESC closes modal');

    // 回到全部产品 -> 编辑从数据集取数（不拼 category_id=null）
    doc.querySelector('#categoryTree .node[data-level="1"]').click();
    await tick(150);
    const first = all[0];
    win.editProduct(first.product_id);
    assert($('modalTitle').textContent === '编辑产品', 'edit modal title correct');
    assert($('fCode').value === String(first.product_code || ''), 'edit modal loads product code from dataset');
    assert($('fName').value === String(first.product_name || ''), 'edit modal loads product name from dataset');
    assert(!fetchCalls.some((u) => u.indexOf('category_id=null') >= 0), 'no category_id=null request');
    win.closeProductModal();

    // 字号档位：默认大字，三档可切换并持久化，不影响数据
    const rootEl = doc.documentElement;
    assert(!!$('fsSwitch'), 'font size switcher exists');
    assert($('fsSwitch').querySelectorAll('button[data-fs]').length === 3, 'switcher has 3 levels');
    assert(rootEl.getAttribute('data-fs') === 'large', 'default scale is large');
    assert(rootEl.classList.contains('pg-fs-boost'), 'boost class on for large');
    assert($('fsSwitch').querySelector('button[data-fs="large"]').classList.contains('active'), 'large button active by default');
    $('fsSwitch').querySelector('button[data-fs="xlarge"]').click();
    assert(rootEl.getAttribute('data-fs') === 'xlarge', 'switching to xlarge updates data-fs');
    assert(win.localStorage.getItem('worklog.products.fs') === 'xlarge', 'scale persisted to localStorage');
    $('fsSwitch').querySelector('button[data-fs="standard"]').click();
    assert(rootEl.getAttribute('data-fs') === 'standard', 'switching to standard updates data-fs');
    assert(!rootEl.classList.contains('pg-fs-boost'), 'boost class removed for standard');
    assert($('productTbody').querySelectorAll('tr[data-pid]').length === pageSize, 'scale switch does not alter rows');
    win.setProductsFontScale('large');

    console.log(checks.join('\n'));
    console.log('\nUI VERIFY PASS (' + checks.length + ' checks)');
    dom.window.close();
})().catch((err) => {
    console.error(err.message);
    console.error('\n' + checks.length + ' checks passed before failure');
    process.exit(1);
});
