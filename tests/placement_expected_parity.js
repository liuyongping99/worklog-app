// placement 期望值口径对照 —— 抽出 placement_count.js 里的解析函数,
// 与 Python 后端 _helpers.compute_placement_expected_zhi / parse_loose_yards 逐案比对。
//
// 用法: node tests/placement_expected_parity.js '<JSON cases>'
//   cases: [{remark, qty, unit}, ...]
// 输出: [{"zhi":..,"hasZhi":..,"san":..,"hasSan":..}, ...]
//
// ⚠️ 为什么要有这个脚本:2026-12-09 抽公共模块时发现,前端 parseRemark 的「支」口径
//   与服务端不一致(前端整段剥掉「X支*Yy」乘法项,连 105 支也一起丢),
//   且前端没有「备注无支 → 用 quantity 兜底」那条规则
//   (服务端 _helpers.compute_placement_expected_zhi 有)。
//   → 同一个备注,前端徽章与服务端徽章会打架。本脚本把这条差异变成可自动拦截的测试。
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
const JS_PATH = path.join(ROOT, 'static', 'js', 'placement_count.js');

// 取出形如 `function name(...) { ... }` 的源码(按花括号配平)
function extractFn(src, name) {
    const m = src.match(new RegExp('function\\s+' + name + '\\s*\\('));
    if (!m) throw new Error('在 placement_count.js 里找不到函数 ' + name);
    let i = src.indexOf('{', m.index);
    let depth = 0;
    for (let j = i; j < src.length; j++) {
        if (src[j] === '{') depth++;
        else if (src[j] === '}') {
            depth--;
            if (depth === 0) return src.slice(m.index, j + 1);
        }
    }
    throw new Error('函数 ' + name + ' 花括号不配平');
}

const src = fs.readFileSync(JS_PATH, 'utf8');
const unitsMatch = src.match(/var\s+COUNTABLE_UNITS\s*=\s*(\[[^\]]*\])\s*;/);
if (!unitsMatch) throw new Error('在 placement_count.js 里找不到 COUNTABLE_UNITS');

const code = [
    'var COUNTABLE_UNITS = ' + unitsMatch[1] + ';',
    extractFn(src, 'parseRemark'),
    extractFn(src, 'computeExpectedZhi'),
    'function run(remark, qty, unit) {',
    '  var p = parseRemark(remark || "");',
    '  p = computeExpectedZhi(p, qty, unit);',
    '  return { zhi: p.zhi, hasZhi: p.hasZhi, san: p.san, hasSan: p.hasSan };',
    '}',
].join('\n');

const sandbox = { console };
vm.createContext(sandbox);
vm.runInContext(code, sandbox);

const cases = JSON.parse(process.argv[2] || '[]');
const out = cases.map(function (c) { return sandbox.run(c.remark, c.qty, c.unit); });
process.stdout.write(JSON.stringify(out));
