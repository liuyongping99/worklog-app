# -*- coding: utf-8 -*-
"""验证 inbound-records 操作列绿色「✅ 已核查」提示完整可见(2026-11-25 修复)。"""
import os
from playwright.sync_api import sync_playwright

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_diag_inbound_green")
os.makedirs(OUT, exist_ok=True)

CHECK_JS = """() => {
  const tg = [...document.querySelectorAll('.date-group[data-locked="0"] .record-verified-toggle')];
  const rows = tg.slice(0, 8).map(t => {
    const cell = t.closest('td.actions-cell'), r = t.getBoundingClientRect(), cr = cell.getBoundingClientRect();
    return {
      text: t.textContent.trim(), display: getComputedStyle(t).display,
      bg: getComputedStyle(t).backgroundColor,
      cellW: Math.round(cr.width), cellScrollW: cell.scrollWidth,
      toggleRight: Math.round(r.right), cellRight: Math.round(cr.right),
      insideCell: r.right <= cr.right + 1,
      whiteSpace: getComputedStyle(cell).whiteSpace, cellFontSize: getComputedStyle(cell).fontSize
    };
  });
  const lockedBadges = [...document.querySelectorAll('.date-group[data-locked="1"] .status-badge')];
  const editableBadges = [...document.querySelectorAll('.date-group[data-locked="0"] .status-badge')];
  const okBtns = [...document.querySelectorAll('.placement-add-btn.placement-ok')];
  const pointBtns = [...document.querySelectorAll('.date-group[data-locked="0"] .placement-add-btn')];
  const samplePoint = pointBtns.length ? (() => {
    const b = pointBtns[0], c = b.closest('td.actions-cell'), r = b.getBoundingClientRect(), cr = c.getBoundingClientRect();
    return {text: b.textContent.trim(), insideCell: r.right <= cr.right + 1, display: getComputedStyle(b).display};
  })() : null;
  return {
    editableToggleCount: tg.length, rows,
    lockedBadge: lockedBadges.length ? {text: lockedBadges[0].textContent.trim(), display: getComputedStyle(lockedBadges[0]).display} : null,
    editableBadgeHidden: editableBadges.every(b => getComputedStyle(b).display === 'none'),
    editableBadgeCount: editableBadges.length,
    placementOkCount: okBtns.length,
    samplePointBtn: samplePoint
  };
}"""

with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1600, "height": 1000})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)[:200]))
    pg.goto("http://127.0.0.1:5050/login", wait_until="domcontentloaded")
    pg.select_option('select[name="staff_id"]', "6221")
    pg.click('button[type="submit"]')
    pg.wait_for_load_state("domcontentloaded", timeout=10000)
    pg.goto("http://127.0.0.1:5050/inbound-records?start_date=2026-10-01&end_date=2026-12-31",
            wait_until="domcontentloaded", timeout=60000)
    pg.wait_for_timeout(2200)

    res = pg.evaluate(CHECK_JS)
    print("CHECK:", res)

    loc = pg.locator('.date-group[data-locked="0"] .record-verified-toggle').first
    loc.scroll_into_view_if_needed()
    pg.wait_for_timeout(300)
    box = loc.bounding_box()
    hit_html = pg.evaluate("""([x,y]) => { const el = document.elementFromPoint(x,y);
        return el ? (el.tagName + '.' + String(el.className) + ' | ' + (el.textContent||'').trim().slice(0,20)) : null; }""",
        [box["x"] + box["width"]/2, box["y"] + box["height"]/2])
    print("HIT_AT_TOGGLE_CENTER:", hit_html)
    hit_ok = bool(hit_html and "record-verified-toggle" in hit_html)

    tr = loc.locator('xpath=ancestor::tr[1]')
    tr.screenshot(path=os.path.join(OUT, "row_fixed.png"))
    pg.screenshot(path=os.path.join(OUT, "full_fixed.png"))

    checks = {
        "绿色提示存在": res["editableToggleCount"] > 0,
        "全部可见且未溢出": all(r["display"] != "none" and r["insideCell"]
                          and r["cellScrollW"] <= r["cellW"] + 1 for r in res["rows"]),
        "可点击命中": hit_ok,
        "锁定态徽章仍显示": res["lockedBadge"] is None or res["lockedBadge"]["display"] != "none",
        "编辑态徽章仍隐藏": res["editableBadgeHidden"],
        "点数按钮未受影响": res["samplePointBtn"] is None or
                       (res["samplePointBtn"]["display"] != "none" and res["samplePointBtn"]["insideCell"]),
        "无 JS 异常": len(errors) == 0,
    }
    # 验证 JS 动态新增明细行:操作列同样享受修复,追加的绿色 toggle 不被裁
    new_row = pg.evaluate("""() => {
      if (typeof buildInboundRecordRow !== 'function') return {err: 'buildInboundRecordRow 非全局'};
      const tbody = document.querySelector('.record-table tbody');
      const rec = {id: 999999999, product_name: '修复自检(不落库)', specification: '', quantity: 1,
                   unit: '支', remark: '', product_code: '', product_aux_unit: '', verified: false};
      const tr = buildInboundRecordRow(rec, 0, tbody);
      const cell = tr.lastElementChild;
      const hasCls = cell.classList.contains('actions-cell');
      const inline = cell.getAttribute('style');
      const tdCount = tr.children.length;
      const btn = document.createElement('button');
      btn.className = 'btn btn-sm record-verified-toggle';
      btn.textContent = '✅ 已核查';
      cell.appendChild(btn);
      tbody.appendChild(tr);
      const r = btn.getBoundingClientRect(), cr = cell.getBoundingClientRect();
      const out = {tdCount, hasCls, inline, cellW: Math.round(cr.width),
                   cellScrollW: cell.scrollWidth, cellRight: Math.round(cr.right),
                   toggleRight: Math.round(r.right), insideCell: r.right <= cr.right + 1,
                   display: getComputedStyle(btn).display};
      tr.remove();
      return out;
    }""")
    print("JS_NEW_ROW:", new_row)
    checks["JS 新增行操作列对齐"] = (isinstance(new_row, dict) and new_row.get("hasCls")
                                  and not new_row.get("inline") and new_row.get("tdCount") == 10
                                  and new_row.get("insideCell") and new_row.get("display") != "none")

    for k, v in checks.items():
        print("  %s: %s" % (k, "PASS" if v else "FAIL"))
    print("PAGE_ERRORS:", errors)
    print("RESULT:", "PASS" if all(checks.values()) else "FAIL")
    b.close()
print("OUT:", OUT)
