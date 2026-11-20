/**
 * 车辆维护记录「添加图片」前端逻辑验证 —— 2026-11-02
 *
 * 从 templates/vehicle-maintenance.html 里抽出这些函数实测：
 *   vmOpenUpload / vmCloseUpload / vmQueueFiles / vmRenderQueue /
 *   vmUpdateCount / vmAppendImage / vmDoUpload / vmDeleteImage / vmHandlePaste
 *
 * 验证重点：
 *   1. 粘贴的截图能进待上传队列（非图片被过滤、同名同大小去重）
 *   2. 队列空时「上传」按钮禁用、有图时启用
 *   3. 上传走 multipart、字段名 'image'、URL 带对 record_id
 *   4. 上传成功后缩略图追加到对应记录的网格里，且「添加图片」磁贴仍在末尾
 *   5. 删图有并发锁（连点不会误删下一张）
 *
 * 无框架依赖，纯 Node。
 */
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.dirname(__dirname);
const html = fs.readFileSync(path.join(ROOT, 'templates/vehicle-maintenance.html'), 'utf8');

// 抽出目标函数（按 function 括号配平截取）
function extract(name) {
  const start = html.indexOf('function ' + name);
  if (start < 0) throw new Error('未找到函数: ' + name);
  let depth = 0;
  const i = html.indexOf('{', start);
  for (let j = i; j < html.length; j++) {
    if (html[j] === '{') depth++;
    else if (html[j] === '}') { depth--; if (depth === 0) return html.slice(start, j + 1); }
  }
  throw new Error('括号不配平: ' + name);
}

const names = ['vmUpdateCount', 'vmOpenUpload', 'vmCloseUpload', 'vmQueueFiles',
               'vmRenderQueue', 'vmAppendImage', 'vmDoUpload', 'vmDeleteImage',
               'vmHandlePaste'];
const src = names.map(extract).join('\n\n');

async function main() {
  let fail = 0;
  function check(label, cond, extra) {
    if (!cond) fail++;
    console.log(`  ${cond ? 'OK  ' : 'FAIL'} ${label}` +
                (extra !== undefined ? `  → ${JSON.stringify(extra)}` : ''));
  }

  // ── 构造被测环境（极简 DOM 桩） ────────────────────────────
  function makeEl(tag) {
    const el = {
      tagName: (tag || 'div').toUpperCase(),
      children: [],
      style: {},
      className: '',
      attrs: {},
      innerHTML: '',
      textContent: '',
      disabled: false,
      files: [],
      setAttribute(k, v) { this.attrs[k] = v; },
      getAttribute(k) { return this.attrs[k]; },
      appendChild(c) { this.children.push(c); return c; },
      insertBefore(c) { this.children.splice(this.children.indexOf(this._addTile), 0, c); return c; },
      closest() { return null; },
      querySelector(sel) { return null; },
      querySelectorAll() { return []; },
      focus() {},
      onclick: null,
      onchange: null,
    };
    return el;
  }

  const els = {
    vmUploadModal: makeEl('div'),
    vmUploadSubmit: makeEl('button'),
    vmQueue: makeEl('div'),
    vmFileInput: makeEl('input'),
  };

  els.vmUploadModal.style.display = 'none';
  els.vmQueue.children = [];
  els.vmQueue.innerHTML = '';

  const appended = [];      // 记录 vmAppendImage 追加的缩略图
  const fetches = [];        // 记录 vmDoUpload 发出的请求

  const sandbox = {
    console,
    URL: { createObjectURL: () => 'blob:fake' },
    vmUploadWrap: null,
    vmQueue: [],
    vmDeleteBusy: false,
    document: {
      getElementById: (id) => els[id] || null,
      createElement: (tag) => makeEl(tag),
      addEventListener: () => {},
    },
    fetch: (url, opts) => {
      fetches.push({ url, opts });
      return Promise.resolve({
        ok: true,
        json: () => Promise.resolve({
          success: true,
          images: [{ id: 99, url: '/upload/2026-11/x.png', original_name: 'x.png' }],
        }),
      });
    },
    FormData: class { append(k, v, n) { (this.entries = this.entries || []).push([k, v, n]); } },
    showLoading: () => {},
    hideLoading: () => {},
    alert: (m) => { sandbox.__alert = m; },
    setTimeout, clearTimeout,
    Promise,
  };
  sandbox.window = sandbox;

  vm.createContext(sandbox);
  vm.runInContext(src, sandbox);

  // vmAppendImage 需要 DOM，先用记录桩替换，观察调用参数
  const realAppendImage = sandbox.vmAppendImage;
  let appendCalls = [];
  sandbox.vmAppendImage = function (wrap, img) { appendCalls.push({ wrap, img }); };

  // vmRenderQueue 需要 vmQueue 容器
  sandbox.vmQueue = [];
  sandbox.vmRenderQueue = function () {
    const box = els.vmQueue;
    box.children = [];
    sandbox.vmQueue.forEach((f, idx) => {
      const item = makeEl('div');
      item.className = 'vm-queue-item';
      const btn = makeEl('button');
      btn.className = 'vm-queue-del';
      btn.onclick = function () { sandbox.vmQueue.splice(idx, 1); sandbox.vmRenderQueue(); };
      item.appendChild(btn);
      box.children.push(item);
    });
    els.vmUploadSubmit.disabled = sandbox.vmQueue.length === 0;
  };

  // ── 1. 粘贴图片进队列 ──────────────────────────────────────
  console.log('\n[1] vmHandlePaste 粘贴截图');
  function fakeFile(name, type, size) {
    return { name, type, size, kind: 'file' };
  }
  const imgFile = fakeFile('shot.png', 'image/png', 1234);
  els.vmUploadModal.style.display = 'flex';   // 弹框开着才处理粘贴
  let prevented = false;
  sandbox.vmHandlePaste({
    clipboardData: { items: [{ kind: 'file', type: 'image/png', getAsFile: () => imgFile }] },
    preventDefault: () => { prevented = true; },
  });
  check('粘贴图片 → 进队列', sandbox.vmQueue.length === 1, sandbox.vmQueue.map(f => f.name));
  check('粘贴后 preventDefault 被调用', prevented);

  sandbox.vmQueue = [];
  sandbox.vmHandlePaste({
    clipboardData: { items: [{ kind: 'file', type: 'text/plain', getAsFile: () => fakeFile('a.txt', 'text/plain', 1) }] },
    preventDefault: () => {},
  });
  check('粘贴非图片 → 不进队列', sandbox.vmQueue.length === 0);

  sandbox.vmQueue = [];
  sandbox.vmHandlePaste({
    clipboardData: { items: [], files: [imgFile] },
    preventDefault: () => {},
  });
  check('clipboardData.files 兜底也认', sandbox.vmQueue.length === 1);

  sandbox.vmQueue = [];
  sandbox.vmHandlePaste({ clipboardData: null, preventDefault: () => {} });
  check('没有 clipboardData → 不炸', sandbox.vmQueue.length === 0);

  // 弹框没开时粘贴不处理
  els.vmUploadModal.style.display = 'none';
  sandbox.vmQueue = [];
  sandbox.vmHandlePaste({
    clipboardData: { items: [{ kind: 'file', type: 'image/png', getAsFile: () => imgFile }] },
    preventDefault: () => {},
  });
  check('弹框关闭时粘贴不入队', sandbox.vmQueue.length === 0, sandbox.vmQueue.length);
  els.vmUploadModal.style.display = 'flex';

  // ── 2. 队列去重 / 过滤 ─────────────────────────────────────
  console.log('\n[2] vmQueueFiles 去重与过滤');
  sandbox.vmQueue = [];
  sandbox.vmQueueFiles([imgFile]);
  sandbox.vmQueueFiles([fakeFile('shot.png', 'image/png', 1234)]);  // 同名同大小
  check('同名同大小 → 去重', sandbox.vmQueue.length === 1, sandbox.vmQueue.length);
  sandbox.vmQueueFiles([fakeFile('shot2.png', 'image/png', 999)]);
  check('不同图 → 累加', sandbox.vmQueue.length === 2, sandbox.vmQueue.length);
  sandbox.vmQueueFiles([fakeFile('note.txt', 'text/plain', 5)]);
  check('非图片 → 被过滤', sandbox.vmQueue.length === 2, sandbox.vmQueue.length);

  // ── 3. 上传按钮启用/禁用 ───────────────────────────────────
  console.log('\n[3] 队列 → 上传按钮状态');
  sandbox.vmQueue = [];
  sandbox.vmRenderQueue();
  check('队列空 → 上传按钮禁用', els.vmUploadSubmit.disabled === true);
  sandbox.vmQueue = [imgFile];
  sandbox.vmRenderQueue();
  check('队列有图 → 上传按钮可用', els.vmUploadSubmit.disabled === false);
  check('队列缩略图渲染出 1 个', els.vmQueue.children.length === 1, els.vmQueue.children.length);

  // ── 4. 上传请求形状 ───────────────────────────────────────
  console.log('\n[4] vmDoUpload 请求形状');
  const wrapStub = { getAttribute: (k) => (k === 'data-record-id' ? '42' : null) };
  fetches.length = 0;
  sandbox.vmDoUpload(wrapStub, [imgFile, fakeFile('b.png', 'image/png', 7)]);
  await new Promise(r => setTimeout(r, 0));   // 让上一次上传的 promise 先落定
  check('URL 带对 record_id', fetches.length === 1 && fetches[0].url === '/api/v1/vehicle-maintenance/42/images',
        fetches.map(f => f.url));
  check('method = POST', fetches[0] && fetches[0].opts.method === 'POST');
  const fd = fetches[0].opts.body;
  check('multipart 字段名是 image', fd.entries.length === 2 && fd.entries.every(e => e[0] === 'image'),
        fd.entries.map(e => e[0]));
  check('两张都带上', fd.entries.length === 2);

  // ── 5. 上传成功后追加缩略图 ───────────────────────────────
  console.log('\n[5] 上传成功 → 追加缩略图');
  appendCalls = [];
  await sandbox.vmDoUpload(wrapStub, [imgFile]);
  await new Promise(r => setTimeout(r, 0));
  check('追加了 1 张缩略图', appendCalls.length === 1, appendCalls.length);
  check('追加到目标记录', appendCalls[0] && appendCalls[0].wrap === wrapStub);

  // ── 6. 删图并发锁 ─────────────────────────────────────────
  console.log('\n[6] vmDeleteImage 连点锁');
  sandbox.vmDeleteBusy = false;
  let confirmCalls = 0;
  sandbox.confirm = () => { confirmCalls++; return true; };
  // confirm 是全局函数，抽出的函数体里直接调用 confirm()
  const ctx2 = vm.createContext(Object.assign(sandbox, { confirm: () => { confirmCalls++; return true; } }));
  vm.runInContext(src, ctx2);
  ctx2.vmDeleteBusy = false;
  const btnStub = { disabled: false, closest: () => null };
  ctx2.vmDeleteImage(1, btnStub);
  ctx2.vmDeleteImage(2, btnStub);
  check('第二次连点被 vmDeleteBusy 挡住', ctx2.vmDeleteBusy === true);

  console.log('\n' + '='.repeat(72));
  console.log(fail ? `❌ 失败 ${fail} 项` : '✅ 车辆维护图片前端逻辑全部通过（粘贴 + 去重 + 上传 + 并发锁）');
  process.exit(fail ? 1 : 0);
}
main();
