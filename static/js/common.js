// === block 0 (HTML 转义工具，全局共用) ===
// 用于把用户数据塞到 innerHTML / input value / src 属性前必须过这一关
// 覆盖场景:品名 / 规格 / 备注 / 客户 / 图片路径 / 任何不可信字符串
function escHtml(s) {
    return String(s == null ? '' : s)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}
// alias:写到 HTML 属性时语义更清晰
function escAttr(s) { return escHtml(s); }

// === block 1 ===
var _imgPreviewRotation = 0;
function showImgPreview(src) {
    var m = document.getElementById('imgPreviewModal');
    var img = document.getElementById('imgPreviewTarget');
    img.src = src;
    img.style.transform = 'rotate(0deg)';
    _imgPreviewRotation = 0;
    m.style.display = 'flex';
}
function closeImgPreview() {
    document.getElementById('imgPreviewModal').style.display = 'none';
}
function imgPreviewRotate() {
    _imgPreviewRotation = (_imgPreviewRotation + 90) % 360;
    document.getElementById('imgPreviewTarget').style.transform = 'rotate(' + _imgPreviewRotation + 'deg)';
}
document.getElementById('imgPreviewModal').addEventListener('click', function(e) {
    if (e.target === this) closeImgPreview();
});
document.addEventListener('keydown', function(e) {
    if (e.key === 'Escape') closeImgPreview();
});

// === block 2 ===
console.log('nav-dropdown script loaded');
var toggles = document.querySelectorAll('.nav-dropdown-toggle');
console.log('found toggles:', toggles.length);
toggles.forEach(function(toggle) {
    toggle.addEventListener('click', function(e) {
        e.preventDefault();
        console.log('toggle clicked');
        var menu = toggle.nextElementSibling;
        console.log('menu:', menu);
        console.log('menu tagName:', menu ? menu.tagName : 'null');
        // 手动添加/移除 class 而不用 toggle
        if (menu.classList.contains('show')) {
            menu.classList.remove('show');
        } else {
            menu.classList.add('show');
        }
        console.log('menu classes after toggle:', menu.className);
    });
});
document.addEventListener('click', function(e) {
    if (!e.target.closest('.nav-dropdown')) {
        document.querySelectorAll('.nav-dropdown-menu.show').forEach(function(m) {
            m.classList.remove('show');
            m.style.display = 'none';
        });
    }
});

// === block 3 ===
function navScroll(dir) {
    var nav = document.querySelector('.nav-links');
    var items = nav.querySelectorAll('li');
    if (items.length === 0) return;
    // 计算10个按钮的宽度
    var tenWidth = 0;
    for (var i = 0; i < Math.min(10, items.length); i++) {
        tenWidth += items[i].offsetWidth;
    }
    tenWidth += 10 * 4; // 加上 gap
    nav.scrollBy({ left: dir * tenWidth, behavior: 'smooth' });
}

function updateNavArrows() {
    var nav = document.querySelector('.nav-links');
    // 2026-09-09: 移动端页(/m/...)无 .nav-links,直接读 scrollWidth 会抛 null 错误,加守卫
    if (!nav) return;
    var leftBtn = document.querySelector('.nav-arrow-left');
    var rightBtn = document.querySelector('.nav-arrow-right');
    var hasOverflow = nav.scrollWidth > nav.clientWidth + 2;
    var itemCount = nav.querySelectorAll('li').length;
    // 11个以上按钮时永远显示箭头（配合横向滚动）
    var alwaysShow = itemCount >= 11;
    if (leftBtn) leftBtn.classList.toggle('show', alwaysShow || (hasOverflow && nav.scrollLeft > 5));
    if (rightBtn) rightBtn.classList.toggle('show', alwaysShow || (hasOverflow && nav.scrollLeft < nav.scrollWidth - nav.clientWidth - 5));
}

document.querySelector('.nav-links')?.addEventListener('scroll', updateNavArrows);
window.addEventListener('DOMContentLoaded', updateNavArrows);
window.addEventListener('resize', updateNavArrows);
// ── 全局 Loading ──
var _loadingTimer = null;
function showLoading(msg) {
    var overlay = document.getElementById('globalLoading');
    var msgEl = document.getElementById('globalLoadingMsg');
    if (!overlay) return;
    msgEl.textContent = msg || '处理中...';
    overlay.style.display = 'flex';
    // 超过 15 秒自动隐藏，防止卡死
    clearTimeout(_loadingTimer);
    _loadingTimer = setTimeout(function() { hideLoading(); }, 15000);
}
function hideLoading() {
    var overlay = document.getElementById('globalLoading');
    if (overlay) overlay.style.display = 'none';
    clearTimeout(_loadingTimer);
}

// ── 按钮 Loading ──
var _btnOriginals = new WeakMap();
function showBtnLoading(btn, label) {
    if (!btn) return;
    // 保存原始文本
    if (!_btnOriginals.has(btn)) {
        _btnOriginals.set(btn, { html: btn.innerHTML, disabled: btn.disabled });
    }
    btn.disabled = true;
    btn.classList.add('loading');
    btn.innerHTML = (label || '保存中...');
}
function hideBtnLoading(btn) {
    if (!btn) return;
    btn.classList.remove('loading');
    btn.disabled = false;
    var orig = _btnOriginals.get(btn);
    if (orig) {
        btn.innerHTML = orig.html;
        btn.disabled = orig.disabled;
    }
}

// ── 剪贴板兜底：页内只读文本框（替代原生 prompt()）────────────
// ⚠️ 原生 prompt() 同样会阻塞渲染线程,而且长文本塞进输入框会溢出。
// 这里给一个可全选的 textarea,用户 Ctrl+C 自己复制。
function showCopyFallback(text, title) {
    var d = document.createElement('dialog');
    d.className = 'pg-confirm';
    d.innerHTML =
        '<div class="pg-confirm-box">' +
            '<div class="pg-confirm-icon">📋</div>' +
            '<div class="pg-confirm-body">' +
                '<div class="pg-confirm-title"></div>' +
                '<div class="pg-confirm-hint">浏览器不允许自动复制,请点「全选」后按 Ctrl+C 手动复制。</div>' +
                '<textarea class="pg-copy-text" readonly></textarea>' +
            '</div>' +
        '</div>' +
        '<menu class="pg-confirm-actions">' +
            '<button type="button" value="select" class="pg-btn pg-btn-ghost">全选</button>' +
            '<button type="button" value="close" class="pg-btn pg-btn-primary">关闭</button>' +
        '</menu>';
    document.body.appendChild(d);
    d.querySelector('.pg-confirm-title').textContent = title || '请手动复制';
    var ta = d.querySelector('.pg-copy-text');
    ta.value = String(text == null ? '' : text);
    d.querySelector('button[value=select]').onclick = function () {
        ta.focus();
        ta.select();
        try { ta.setSelectionRange(0, ta.value.length); } catch (e) { /* 旧浏览器忽略 */ }
    };
    d.querySelector('button[value=close]').onclick = function () { d.close('close'); };
    d.addEventListener('close', function () { d.remove(); });
    d.showModal();
    ta.focus();
    ta.select();
    return d;
}

// ── 页内轻提示（替代原生 alert()）──────────────────────────────
// ⚠️ **绝不用原生 alert()** —— 在嵌入式 / 无头浏览器里它会**阻塞渲染线程**，
//    整页彻底无响应（服务端 API 却一直 200，极易误判成后端挂了）。
// kind: 'error' | 'success' | 'warn' | 'info'（默认 info）
function pageToast(msg, kind) {
    var el = document.getElementById('pageToast');
    if (!el) {
        el = document.createElement('div');
        el.id = 'pageToast';
        document.body.appendChild(el);
    }
    kind = kind || 'info';
    var icons = { error: '⛔', success: '✅', warn: '⚠️', info: 'ℹ️' };
    // 用 textContent 拼,绝不 innerHTML —— 消息里可能带用户数据（品名/备注）
    el.textContent = '';
    var icon = document.createElement('span');
    icon.className = 'page-toast-icon';
    icon.textContent = icons[kind] || '';
    var txt = document.createElement('span');
    txt.className = 'page-toast-text';
    txt.textContent = String(msg == null ? '' : msg);
    el.appendChild(icon);
    el.appendChild(txt);
    el.className = 'page-toast show ' + kind;
    clearTimeout(pageToast._t);
    // 错误多留一会儿（信息量大、要看清）
    pageToast._t = setTimeout(function () {
        el.className = 'page-toast ' + kind;
    }, kind === 'error' ? 5000 : 3200);
}

// ── 页内二次确认（替代原生 confirm()）────────────────────────────
// ⚠️ 同上：**绝不用原生 confirm()** —— 它在嵌入式 / 无头浏览器里会阻塞整页。
// 用原生 <dialog> 元素 → 自带焦点陷阱 / Esc 关闭 / ::backdrop 遮罩。
// opts: { danger: bool, okText: str, cancelText: str, title: str, hideCancel: bool }
//   danger=true → 红色确定按钮 + ⚠ 图标(删除类操作必须显式传)
//   hideCancel=true → 只剩一个按钮(纯「告知」型提示,没有分支)
function confirmDialog(msg, onConfirm, opts) {
    opts = opts || {};
    var danger = !!opts.danger;
    var hideCancel = !!opts.hideCancel;
    var okText = opts.okText || (danger ? '确定删除' : '确定');
    var cancelText = opts.cancelText || '取消';
    var title = opts.title || (danger ? '确认删除' : '请确认');
    var icon = danger ? '⚠️' : '❓';

    var d = document.createElement('dialog');
    d.className = 'pg-confirm' + (danger ? ' pg-confirm-danger' : '');
    d.innerHTML =
        '<div class="pg-confirm-box">' +
            '<div class="pg-confirm-icon">' + icon + '</div>' +
            '<div class="pg-confirm-body">' +
                '<div class="pg-confirm-title"></div>' +
                '<div class="pg-confirm-msg"></div>' +
            '</div>' +
        '</div>' +
        '<menu class="pg-confirm-actions">' +
            '<button type="button" value="cancel" class="pg-btn pg-btn-ghost"></button>' +
            '<button type="button" value="ok" class="pg-btn ' +
                (danger ? 'pg-btn-danger' : 'pg-btn-primary') + '"></button>' +
        '</menu>';
    document.body.appendChild(d);
    // 文本走 textContent —— 消息里可能有用户数据
    d.querySelector('.pg-confirm-title').textContent = title;
    d.querySelector('.pg-confirm-msg').textContent = String(msg == null ? '' : msg);
    d.querySelector('button[value=ok]').textContent = okText;
    var cancelBtn = d.querySelector('button[value=cancel]');
    if (hideCancel) {
        cancelBtn.remove();
    } else {
        cancelBtn.textContent = cancelText;
        // 安全默认:焦点落在「取消」上(危险操作不该一按回车就删)
        cancelBtn.focus();
    }
    if (hideCancel) { d.querySelector('button[value=ok]').focus(); }

    d.querySelector('button[value=ok]').onclick = function () { d.close('ok'); };
    if (!hideCancel) {
        cancelBtn.onclick = function () { d.close('cancel'); };
    }
    // 点遮罩 = 取消
    d.addEventListener('click', function (e) {
        if (e.target === d) { d.close('cancel'); }
    });
    d.addEventListener('close', function () {
        if (d.returnValue === 'ok' && typeof onConfirm === 'function') { onConfirm(); }
        d.remove();
    });
    d.showModal();
    return d;
}

