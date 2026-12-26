// jsdom 契约套件的**命令行入口**(npm run test:jsdom)。
//
// 为什么要它:仓库长期没有 package.json / package-lock.json,node_modules/ 被当成
// 「历史残留」忽略 —— 谁也说不清该装哪个 jsdom 版本,换机即静默失去 tests/ 下
// 整块前端契约覆盖。现在依赖已锁死(package-lock.json),本脚本提供一条
// 「不经过 pytest 也能跑前端契约」的入口,便于本地快速自查。
//
// 与 tests/test_jsdom_contracts.py 的关系:两者共用同一套发现规则
//   - require('jsdom')      → 是 jsdom 契约脚本
//   - process.argv[2]       → 是 CLI 型(需要外部传 HTML 文件路径),本脚本跳过
// CLI 型由各自的 tests/*.py 显式调用(见 test_jsdom_contracts.py 的反向守门)。
//
// 用法:
//   npm ci            # 装依赖(锁死版本)
//   npm run test:jsdom

const fs = require('fs');
const path = require('path');
const { spawnSync } = require('child_process');

const TESTS_DIR = __dirname;

const JSDOM_REQUIRE_RE = /require\(\s*['"]jsdom['"]\s*\)/;
const CLI_ARG_RE = /process\.argv\s*\[\s*2\s*\]/;

// 把 JS 注释抹成空格(保留行数与列位),字符串字面量原样保留。
// 识别「用没用 jsdom」「是不是 CLI 型」靠的是**代码**,但注释里常写着
// `require('jsdom')` / `process.argv[2]`(说明用法)—— 朴素正则会把注释当代码,
// 把套件入口自己误判成「CLI 型孤儿」。
//
// ⚠️ 必须**逐行**处理:JS 的正则字面量里可以带引号 ——
// `/require\(\s*['"]jsdom['"]\s*\)/` 这行里的引号**不成对**,
// 逐字符状态机会在此进入字符串态再也没出来 → 后面的注释全都不被剥离。
// 逐行处理时引号状态每行重置。规则与 tools/check_node_deps.py 一致。
function stripLineComment(line) {
  let inStr = null;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (inStr) {
      if (ch === '\\') { i++; continue; }
      if (ch === inStr) inStr = null;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === '`') { inStr = ch; continue; }
    if (ch === '/' && line[i + 1] === '/') {
      return line.slice(0, i) + ' '.repeat(line.length - i);
    }
  }
  return line;
}

function stripJsComments(src) {
  const noBlock = src.replace(/\/\*[\s\S]*?\*\//g, m => m.replace(/[^\n]/g, ' '));
  return noBlock.split('\n').map(stripLineComment).join('\n');
}

function discover() {
  const auto = [];
  const cli = [];
  for (const name of fs.readdirSync(TESTS_DIR).sort()) {
    if (!name.endsWith('.js')) continue;
    if (name === path.basename(__filename)) continue;
    const src = fs.readFileSync(path.join(TESTS_DIR, name), 'utf8');
    const code = stripJsComments(src);
    if (!JSDOM_REQUIRE_RE.test(code)) continue;
    if (CLI_ARG_RE.test(code)) cli.push(name);
    else auto.push(name);
  }
  return { auto, cli };
}

function main() {
  const { auto, cli } = discover();

  if (!auto.length) {
    console.error('❌ 没发现任何 jsdom 契约脚本 —— 发现规则坏了?');
    process.exit(1);
  }

  console.log('=== jsdom 契约套件 ===');
  console.log('自动执行 %d 个;CLI 型 %d 个(由各自的 pytest 调用,本套件跳过):',
    auto.length, cli.length);
  if (cli.length) console.log('  CLI 型: ' + cli.join(', '));
  console.log('');

  const failed = [];
  for (const name of auto) {
    const started = Date.now();
    const res = spawnSync(process.execPath, [path.join(TESTS_DIR, name)], {
      cwd: path.join(TESTS_DIR, '..'),
      encoding: 'utf8',
      timeout: 180000,
    });
    const secs = ((Date.now() - started) / 1000).toFixed(1);
    if (res.error) {
      console.log(`❌ ${name}  (${secs}s)  ${res.error.message}`);
      failed.push(name);
    } else if (res.status !== 0) {
      console.log(`❌ ${name}  (${secs}s)  退出码 ${res.status}`);
      if (res.stdout) console.log(res.stdout.trimEnd().split('\n').slice(-25).join('\n'));
      if (res.stderr) console.log(res.stderr.trimEnd().split('\n').slice(-25).join('\n'));
      failed.push(name);
    } else {
      console.log(`✅ ${name}  (${secs}s)`);
    }
  }

  console.log('');
  if (failed.length) {
    console.error(`❌ ${failed.length}/${auto.length} 个 jsdom 契约脚本失败:`);
    failed.forEach(n => console.error('   - ' + n));
    process.exit(1);
  }
  console.log(`✅ ${auto.length}/${auto.length} 个 jsdom 契约脚本全部通过`);
  process.exit(0);
}

main();
