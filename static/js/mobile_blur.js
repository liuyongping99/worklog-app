/* global cv */

// OpenCV.js 由三页移动端模板以 async 方式加载，wasm 初始化完成后 cv.Mat 才可用。
// 本地化到 /static/vendor/opencv.js 后加载很快，但手机上首次拍照仍可能早于 wasm 就绪，
// 因此给一个有限的等待窗口；超时仍走原有的「放行」兜底。
function _cvReady() {
  return typeof cv !== "undefined" && cv && typeof cv.Mat === "function";
}

async function _waitForCv(maxMs) {
  const deadline = Date.now() + maxMs;
  while (!_cvReady() && Date.now() < deadline) {
    await new Promise(function (resolve) { setTimeout(resolve, 50); });
  }
  return _cvReady();
}

window.mobileBlurCheck = async function (file) {
  // 兜底：OpenCV.js 未就绪或失败 → 放行
  if (!_cvReady() && !(await _waitForCv(3000))) {
    return { ok: true, variance: -1, dataURL: null, skipped: true };
  }

  let src = null, gray = null, lap = null, mean = null, stddev = null;
  try {
    const dataURL = await new Promise((res, rej) => {
      const r = new FileReader();
      r.onload = () => res(r.result);
      r.onerror = rej;
      r.readAsDataURL(file);
    });
    const img = new Image();
    img.src = dataURL;
    await new Promise((res, rej) => { img.onload = res; img.onerror = rej; });
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(img, 0, 0);

    src = cv.imread(canvas);
    gray = new cv.Mat();
    cv.cvtColor(src, gray, cv.COLOR_RGBA2GRAY);
    lap = new cv.Mat();
    cv.Laplacian(gray, lap, cv.CV_64F);
    // 4.10.0 构建的签名是 meanStdDev(src, mean, stddev)，结果写进两个输出 Mat；
    // 旧的单参数 meanStdDev(lap).stddev[0] 会抛 BindingError 并被 catch 吞掉，
    // 导致模糊检测永远静默放行（且泄漏 Mat）。
    mean = new cv.Mat();
    stddev = new cv.Mat();
    cv.meanStdDev(lap, mean, stddev);
    const variance = stddev.data64F[0] ** 2;

    // 拿不到有效方差时放行并留痕，绝不能因为 NaN 把正常照片全拦掉。
    if (!Number.isFinite(variance)) {
      console.warn("[mobileBlurCheck] non-finite variance, pass through");
      return { ok: true, variance: -1, dataURL: dataURL, skipped: true, error: "non-finite variance" };
    }
    return { ok: variance >= 80, variance, dataURL, skipped: false };
  } catch (e) {
    return { ok: true, variance: -1, dataURL: null, skipped: true, error: String(e) };
  } finally {
    [src, gray, lap, mean, stddev].forEach(function (m) {
      if (!m) return;
      try { m.delete(); } catch (_) { /* already deleted */ }
    });
  }
};
