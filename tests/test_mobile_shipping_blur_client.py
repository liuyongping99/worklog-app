"""客户端 Laplacian 糊图检查：真实浏览器回归（不依赖 CDN）。

opencv.js 来自 static/vendor/opencv.js（由 tools/_fetch_opencv_vendor.py 落地，
wasm 已内嵌），mobile_blur.js 来自 static/js/。历史上本用例固定 skip，原因是
CDN 上的 @techstark/opencv-js@4.10.0 版本根本不存在（404），cv 从未就绪；
2026-11-26 本地化 + 修正 meanStdDev 签名后改为实跑。

用法: python -X utf8 -m pytest tests/test_mobile_shipping_blur_client.py -q
"""
import os

import pytest
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR = os.path.join(ROOT, "static", "vendor", "opencv.js").replace("\\", "/")
BLUR_JS = os.path.join(ROOT, "static", "js", "mobile_blur.js").replace("\\", "/")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"


@pytest.fixture(scope="module")
def browser():
    if not os.path.exists(EDGE):
        pytest.skip("本机未找到 Edge，跳过真实浏览器回归")
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(executable_path=EDGE, headless=True,
                                  args=["--no-sandbox"])
        except Exception as exc:  # pragma: no cover - environment dependent
            pytest.skip("Edge 启动失败：%s" % exc)
        yield b
        b.close()


def _write_test_page(tmpdir, with_cv=True):
    page = os.path.join(str(tmpdir), "blur_test_%s.html" % ("cv" if with_cv else "nocv"))
    opencv_tag = '<script src="file:///%s"></script>' % VENDOR if with_cv else ""
    with open(page, "w", encoding="utf-8") as f:
        f.write("""<!doctype html><html><head><meta charset="utf-8">
%s
</head><body>
<script src="file:///%s"></script>
</body></html>""" % (opencv_tag, BLUR_JS))
    return "file:///" + page.replace("\\", "/")


PROBE = """async () => {
  function makeFile(blur) {
    const c = document.createElement('canvas');
    c.width = 80; c.height = 80;
    const ctx = c.getContext('2d');
    ctx.filter = blur ? 'blur(3px)' : 'none';
    ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, 80, 80);
    ctx.fillStyle = '#000';
    for (let y = 0; y < 80; y += 8) ctx.fillRect(0, y, 80, 4);
    ctx.filter = 'none';
    return new Promise(res => c.toBlob(
      b => res(new File([b], 'x.png', {type: 'image/png'})), 'image/png'));
  }
  return {
    sharp: await window.mobileBlurCheck(await makeFile(false)),
    blurred: await window.mobileBlurCheck(await makeFile(true)),
  };
}"""


def test_sharp_passes_blurred_blocked(browser, tmp_path):
    """清晰图放行、模糊图被拦；且两条都不是「未就绪」兜底。"""
    page = browser.new_page()
    page.goto(_write_test_page(tmp_path), wait_until="load", timeout=120000)
    page.wait_for_function("typeof cv !== 'undefined' && cv && typeof cv.Mat === 'function'",
                           timeout=90000)
    result = page.evaluate(PROBE)
    sharp, blurred = result["sharp"], result["blurred"]
    print("[blur] sharp=%s blurred=%s" % (
        {k: round(v, 1) if isinstance(v, float) else v for k, v in sharp.items() if k != "dataURL"},
        {k: round(v, 1) if isinstance(v, float) else v for k, v in blurred.items() if k != "dataURL"}))
    assert sharp["skipped"] is False and sharp["ok"] is True
    assert sharp["variance"] >= 80
    assert blurred["skipped"] is False and blurred["ok"] is False
    assert blurred["variance"] < 80
    page.close()


def test_opencv_missing_falls_back_to_pass(browser, tmp_path):
    """没有 cv 时必须在有限等待后放行，不能卡住拍照。"""
    page = browser.new_page()
    page.goto(_write_test_page(tmp_path, with_cv=False), wait_until="load", timeout=60000)
    result = page.evaluate("""async () => window.mobileBlurCheck(new File(['x'], 'x.txt'))""")
    assert result["skipped"] is True and result["ok"] is True
    page.close()
