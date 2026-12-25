"""共享辅助：图片上传、文件存储、单位换算、备注校验等。

所有订单蓝图（出货/入库/装柜）共用的工具函数集中在这里。
"""
import os
import re
import uuid
import base64
import shutil
import logging
import sqlite3
from datetime import datetime
from flask import request
from rapidfuzz import fuzz


# 仓库根目录 / 上传根目录 —— 单一权威定义在 models/_paths.py（2026-12-13 收敛）
# 这里 re-export 保持 `from blueprints._helpers import BASE_DIR` 的旧导入路径不变。
from models._paths import BASE_DIR, UPLOAD_ROOT

# 备份根目录：上传图片同步备份到此（best-effort，失败不阻塞上传）
EBAK_UPLOAD_ROOT = r'E:\BAK\upload'

_logger = logging.getLogger(__name__)


# =====================================================================
#  图片上传
# =====================================================================

def get_upload_dir(month_str=None):
    """返回上传目录，自动创建。

    Args:
        month_str: 月份字符串如 '2026-06'，默认当月

    Returns:
        (upload_dir, month_str) 二元组
    """
    if month_str is None:
        month_str = datetime.now().strftime('%Y-%m')
    upload_dir = os.path.join(BASE_DIR, 'upload', month_str)
    os.makedirs(upload_dir, exist_ok=True)
    return upload_dir, month_str


def backup_to_ebak(filepath):
    """把上传落盘的图片同步备份一份到 E:\\BAK\\upload\\<YYYY-MM>\\<同名>。

    设计要点：
    - best-effort：E 盘不存在/不可写/空间不足时，仅记 warning 日志，不抛异常，
      上传业务不受影响（备份是附加能力，不能让备份盘故障阻断业务）。
    - 目录结构与原 upload 目录同构（YYYY-MM 带横杠，与 get_upload_dir 一致），
      便于原/备一一核对与恢复。month_str 从 filepath 父目录名推算，不重新取当月，
      避免跨月边界（月末 23:59 上传、月初 00:00 备份时目录错位）。
    - 备份的是上传时的原始文件（rotation 之前）；衍生版本（旋转后）不单独备份。
    - 同名已存在则跳过（uuid 碰撞极罕见；重复调用安全，幂等）。
    """
    try:
        parent_name = os.path.basename(os.path.dirname(filepath))
        bak_dir = os.path.join(EBAK_UPLOAD_ROOT, parent_name)
        os.makedirs(bak_dir, exist_ok=True)
        bak_path = os.path.join(bak_dir, os.path.basename(filepath))
        if os.path.exists(bak_path):
            return  # 幂等：已备份过
        shutil.copy2(filepath, bak_path)
    except Exception as e:
        _logger.warning('backup_to_ebak 失败(忽略,不阻塞上传): %s | err=%s', filepath, e)


def save_base64_image(data_url, ext='png'):
    """从 data URL (data:image/...;base64,...) 解码并保存，返回绝对路径。"""
    header, b64 = data_url.split(',', 1)
    if 'png' in header:
        ext = 'png'
    elif 'jpeg' in header or 'jpg' in header:
        ext = 'jpg'
    elif 'gif' in header:
        ext = 'gif'
    elif 'webp' in header:
        ext = 'webp'
    upload_dir, _ = get_upload_dir()
    filename = f"{uuid.uuid4().hex}.{ext}"
    filepath = os.path.join(upload_dir, filename)
    with open(filepath, 'wb') as f:
        f.write(base64.b64decode(b64))
    return filepath


def save_uploaded_file(file_storage):
    """保存 Flask FileStorage 对象到 upload 目录，返回 (filepath, original_name)。"""
    original_name = file_storage.filename or ''
    if '.' in original_name:
        ext = original_name.rsplit('.', 1)[-1].lower()
    else:
        ext = 'png'
    if ext not in ['png', 'jpg', 'jpeg', 'gif', 'webp']:
        ext = 'png'
    upload_dir, _ = get_upload_dir()
    filename = f"{uuid.uuid4().hex}.{ext}"
    filepath = os.path.join(upload_dir, filename)
    file_storage.save(filepath)
    return filepath, original_name


# =====================================================================
#  落盘保存（出货/入库/装柜共用，2026-12-13 收敛）
# =====================================================================
#  原先 shipping.py / inbound.py / loading.py 各自抄了一份同名同逻辑的
#  _save_one_uploaded_file / _save_one_base64_image（6 处副本），
#  改校验规则要同时改三份 → 行为漂移风险。现统一到此处。
#
#  与 save_base64_image / save_uploaded_file 的区别（后者是弱版，别混用）：
#    - 本组做完整四层校验：扩展名白名单 + 大小 + magic bytes + Pillow 真实解码
#    - 本组落盘后自动备份到 E:\BAK\upload（best-effort，失败不阻塞上传）
#  弱版（save_*）只负责「原样存盘」，调用方需自行校验。

def save_one_uploaded_file(file, upload_dir=None):
    """保存一个上传文件到 upload 目录，返回 (filepath, original_name)。

    失败抛 ValueError（扩展名/大小/magic/Pillow 任一层不过）。
    """
    if not file or not file.filename:
        raise ValueError('未选择文件')
    ext = check_uploaded_image(file)  # 契约:返回值【自带前导点】,如 '.png'
    # 兼容两种写法,避免拼出 'xxx..png' 这种双点文件名
    if not ext.startswith('.'):
        ext = '.' + ext
    if upload_dir is None:
        upload_dir, _ = get_upload_dir()
    filename = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(upload_dir, filename)
    file.save(filepath)
    validate_image_content(filepath)
    backup_to_ebak(filepath)
    return filepath, file.filename


def save_one_base64_image(data_url, upload_dir=None):
    """保存一个 data:image base64 到 upload 目录。失败抛 ValueError。"""
    if not data_url or not data_url.startswith('data:image'):
        raise ValueError('无效的图片数据')
    header, base64_data = data_url.split(',', 1)
    hl = header.lower()
    if 'png' in hl:
        ext = 'png'
    elif 'gif' in hl:
        ext = 'gif'
    elif 'webp' in hl:
        ext = 'webp'
    else:
        ext = 'jpg'
    img_bytes = base64.b64decode(base64_data)
    if upload_dir is None:
        upload_dir, _ = get_upload_dir()
    filename = f"{uuid.uuid4().hex}.{ext}"
    filepath = os.path.join(upload_dir, filename)
    with open(filepath, 'wb') as f:
        f.write(img_bytes)
    validate_image_content(filepath)
    backup_to_ebak(filepath)
    return filepath, 'pasted_image'


def handle_order_image_upload():
    """统一的图片上传入口（出货/入库/装柜通用）：
    - JSON + base64 粘贴
    - multipart 文件上传
    返回 (json_response, http_status)
    """
    if request.is_json:
        data = request.get_json()
        image_data = data.get('image')
        if image_data and image_data.startswith('data:image'):
            filepath = save_base64_image(image_data)
            return {'filepath': filepath, 'original_name': ''}

    if 'image' in request.files:
        file = request.files['image']
        if file.filename:
            filepath, original_name = save_uploaded_file(file)
            return {'filepath': filepath, 'original_name': original_name}

    return None


# =====================================================================
#  商品单位提示（出货/入库通用）
# =====================================================================

def get_ypp(product_name, spec, units_cache=None):
    """从商品名 + 规格匹配 YPP（yards per piece），返回浮点码/支。

    Args:
        product_name: 商品名
        spec: 规格字符串
        units_cache: 可选的 units 列表（避免在循环中反复查 DB），
                     元素需有 product_name/spec_keyword/yards_perPiece/is_usingyardforcounting 字段
                     （为兼容 sqlite3.Row，访问用 []）

    Returns:
        float YPP（>0 表示启用码数提示），0 表示不适用
    """
    from models import ProductUnit  # 延迟导入避免循环依赖
    if units_cache is not None:
        matched = _match_unit_in_cache(product_name, spec, units_cache)
    else:
        matched = ProductUnit.get_match(product_name, spec)
    if matched and matched['is_usingyardforcounting']:
        return matched['yards_per_piece'] / 100.0
    return 0


def _match_unit_in_cache(product_name, spec, units_cache):
    """在预加载的 units 列表里找匹配项。先找 spec_keyword 匹配的，未命中则取默认行。

    与 ProductUnit.get_match 和 JS 端 ProductRowUtils.findUnit 行为一致：两轮匹配，
    避免默认行（无 spec_keyword）排在前面时抢在精确匹配之前返回。
    """
    spec_lower = (spec or '').lower()
    # 第一轮：优先匹配有 spec_keyword 且关键字在 spec 中的行
    if spec_lower:
        for u in units_cache:
            if u['product_name'] != product_name:
                continue
            kw = u['spec_keyword']
            if kw and kw.lower() in spec_lower:
                return u
    # 第二轮：兜底取没有 spec_keyword 的默认行
    for u in units_cache:
        if u['product_name'] != product_name:
            continue
        if not u['spec_keyword']:
            return u
    return None


def calc_hint(quantity_str, ypp, unit=None, remark=None):
    """根据数量和 YPP 算支数提示，如 "33支" 或 "33支+0.5码"。

    Args:
        quantity_str: 数量字符串（如 "50"）
        ypp: 码/支（>0 才计算）
        unit: 单位（可选）。当单位为"支"时直接返回数量作为支数提示
        remark: 备注（可选）。当无 YPP 配置时，从备注中提取支数作为兜底

    Returns:
        str 提示，空串表示不适用
    """
    try:
        qty = float(quantity_str)
    except (ValueError, TypeError):
        return ''
    # 优先级 0:备注里有 *Yy(per_piece) → 用 per_piece 算(与 check_remark 同构)
    # 见 :182-229 check_remark 的 per_piece 抽取规则
    if remark:
        m_mul1 = re.search(r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', remark)
        if m_mul1:
            per_piece = float(m_mul1.group(1))
        else:
            m_mul2 = re.search(r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', remark)
            if m_mul2:
                per_piece = float(m_mul2.group(2))
            else:
                per_piece = None
        if per_piece is not None and per_piece > 0:
            pieces = int(qty / per_piece)
            remainder = qty - (pieces * per_piece)
            if remainder < 0.01:
                return f'{pieces}支'
            return f'{pieces}支+{round(remainder, 2)}码'
    # 单位已经是支：直接以数量作为支数提示（无需 YPP 配置）
    if unit == '支':
        if qty == int(qty):
            return f'{int(qty)}支'
        return f'{qty}支'
    # 单位是码（或其他）：需要 YPP 配置才能换算
    if ypp > 0:
        pieces = int(qty / ypp)
        remainder = qty - (pieces * ypp)
        if remainder < 0.01:
            return f'{pieces}支'
        return f'{pieces}支+{round(remainder, 2)}码'
    # 兜底：从备注中提取支数（如 kg 计重的无纺布备注 "3支"）
    if remark:
        m = re.search(r'(\d+)支', remark)
        if m:
            return f'{m.group(1)}支'
    return ''


def pieces_equivalent(quantity, ypp):
    """库存码数 → 换算支数文本，与 calc_hint 同一口径（整数支 + 散码）。

    用于库存页「换算支数」列：**只按 YPP 配置换算，不看 unit 字段** ——
    `unit='支'` 实为码数的历史行真实存在，按 unit 分流会算错。

    Returns:
        '100支' / '5支+28码' / ''（未配置 YPP 或数量无效 → 不适用）
    """
    if not ypp or ypp <= 0:
        return ''
    try:
        qty = float(quantity)
    except (ValueError, TypeError):
        return ''
    if qty == 0:
        return '0支'
    sign = '-' if qty < 0 else ''
    hint = calc_hint(str(abs(qty)), ypp, unit=None, remark=None)
    if not hint:
        return ''
    # calc_hint 的 round(..., 2) 会把整码写成 '28.0码'，这里只做显示规范化
    return sign + re.sub(r'(?<!\d)(\d+)\.0(?=码)', r'\1', hint)


def compute_total_yards_from_remark(remark, ypp, quantity_str=None):
    """从备注(优先)或 quantity(兜底)算出总码数。

    与 check_remark 共享同一套正则(* 形式 + 散码),逻辑等价于其内部
    `expected = pieces * yards_per_piece + loose`,但返回数值供业务复用
    (如「按 y 卖」商品入库智能文本添加自动归一化为码数合计)。

    Args:
        remark: 备注字符串(如 "10支+2码"、"3支*48.5y+2y"、"5支");允许为空
        ypp:   该商品的 yards_per_piece(码/支);<=0 表示不适用
        quantity_str: 数量字符串(可选)。当备注里没 X支 但 DeepSeek 给的
                      quantity 是数字(支数)时,按 quantity × ypp 兜底算出总码数
                      —— 处理「环保杂胶 1.2白硬加面 10」这种输入 DeepSeek
                      不会主动把支+码写进 remark 的场景。

    Returns:
        float 总码数;无法解析返回 None(ypp 无效 / quantity 也不可用)。
    """
    if ypp <= 0:
        return None
    # 1) remark 路径:精确,带散码
    if remark:
        m_pieces = re.search(r'(\d+)支', remark)
        if m_pieces:
            pieces = int(m_pieces.group(1))
            # 抓 * 形式(两种顺序都支持)
            per_piece = None
            m_mul1 = re.search(r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', remark)
            if m_mul1:
                per_piece = float(m_mul1.group(1))
            else:
                m_mul2 = re.search(r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', remark)
                if m_mul2:
                    per_piece = float(m_mul2.group(2))
            # 把 * 形式整段抠掉,剩下 [+Yy / 裸 Yy] 才算散码
            remark_no_mul = re.sub(
                r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', '', remark
            )
            remark_no_mul = re.sub(
                r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', '', remark_no_mul
            )
            loose = sum(
                float(m) for m in re.findall(r'(\d+(?:\.\d+)?)[yY码]', remark_no_mul)
            )
            yards_per_piece = per_piece if per_piece is not None else ypp
            return round(pieces * yards_per_piece + loose, 2)
    # 2) quantity 兜底:把 quantity 当成「支数」,总码 = pieces × ypp
    if quantity_str:
        try:
            qty = float(quantity_str)
            return round(qty * ypp, 2)
        except (ValueError, TypeError):
            return None
    return None


def check_remark(remark, quantity_str, ypp):
    """校验备注里 "X支" + 散码是否与 quantity 一致。

    备注语义：
      - "X支*Yy"  → 乘法：X 支，每支 Y 码，期望 = X × Y
      - "X支+Yy"  → 加法：X 支 + Y 码散码，期望 = X × ypp + Y
      - 两种可混合，如 "3支*48.5y+2y" → 期望 = 3 × 48.5 + 2

    Returns:
        '' (一致) / 'info' (轻微不一致，单支) / 'warn' (明显不一致)
    """
    if not remark or ypp <= 0:
        return ''
    m_pieces = re.search(r'(\d+)支', remark)
    if not m_pieces:
        return ''
    pieces = int(m_pieces.group(1))

    # 1) 抓 * 形式（两种顺序都支持）
    per_piece = None
    m_mul1 = re.search(r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', remark)
    if m_mul1:
        per_piece = float(m_mul1.group(1))
    else:
        m_mul2 = re.search(r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', remark)
        if m_mul2:
            per_piece = float(m_mul2.group(2))

    # 2) 把 * 形式整段抠掉，剩下 [+Yy / 裸 Yy] 才算散码
    remark_no_mul = re.sub(
        r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', '', remark
    )
    remark_no_mul = re.sub(
        r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', '', remark_no_mul
    )
    loose = sum(
        float(m) for m in re.findall(r'(\d+(?:\.\d+)?)[yY码]', remark_no_mul)
    )

    yards_per_piece = per_piece if per_piece is not None else ypp
    expected = pieces * yards_per_piece + loose
    try:
        actual = float(quantity_str)
    except (ValueError, TypeError):
        return ''
    if abs(expected - actual) <= 0.01:
        return ''
    return 'info' if pieces == 1 else 'warn'


def parse_loose_yards(remark):
    """从备注解析散码数(= `+Yy` / 裸 `Yy` 之和,排除 `X支*Yy` 乘法项里的 Yy)。

    备注语义:
      - ``X支*Yy`` 或 ``Yy*X支`` → 乘法项里的 Yy 不是散码,是「每支码数」,要抠掉
      - ``X支+Yy`` → 加法项里的 Yy 才是散码
      - ``裸 Yy``(无「支」配套)也按散码计入

    Returns:
        (loose_yards: float, has_loose: bool)
        - 备注为空 / 无任何 Yy 命中 → (0.0, False)
        - 否则返回累计的散码码数(整数也以 float 返回,如 37.0)
        - 输入为 None 或空串 → (0.0, False)

    Note:
        - 此函数 2026-10-09 新增,作为出货/入库/装柜三页 + 移动端 placement 散码
          期望值解析的**唯一真源**。先前每页各自定义 ``SANMA_RE``(粗匹配所有 ``\\d+y``),
          误把 ``105支*32y+37y`` 里的 ``32y`` 也算进散码 → expected=69(应=37)。
        - 算法与 ``check_remark`` 共享「先抠掉乘法项」的子步骤,但 ``check_remark`` 还要
          校验 expected=pieces*ypp+loose 与 quantity 一致;``parse_loose_yards`` 只单独
          返回散码,供 placement 比对用(placement 比对维度是「散码清点 vs 散码期望」,
          与 quantity 无直接关联)。
        - 支持小数:``3.5y``、``+0.5y`` 都能识别(``(\\d+(?:\\.\\d+)?)``)。
        - 单位兼容:``y`` / ``Y`` / ``码``(中文)都接受。
    """
    if not remark:
        return 0.0, False
    # 抠掉两种乘法形式,剩下 [+Yy / 裸 Yy] 才算散码
    no_mul = re.sub(
        r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', '', remark
    )
    no_mul = re.sub(
        r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', '', no_mul
    )
    matches = re.findall(r'(\d+(?:\.\d+)?)\s*[yY码]', no_mul)
    if not matches:
        return 0.0, False
    loose = sum(float(m) for m in matches)
    return loose, True


def check_qty_invalid(quantity):
    """数量本身是否非法（空 / 非数字 / 含「货-」等非数字字符）。

    与 mismatch / piece_mismatch 独立：一条数量非法的行同时也可能命中 mismatch，
    两个标志互不覆盖（前者是"数量读不出来"，后者是"数量与规则对不上"）。

    Returns:
        True 非法 / False 正常
    """
    raw = str(quantity or '').strip()
    if not raw:
        return True
    try:
        float(raw)
        return False
    except (TypeError, ValueError):
        return True


def annotate_import_validation(records, units_cache=None, piece_convs=None):
    """给刚导入的明细行**原地**打上校验标志（不落库，仅响应体携带）。

    概述 §f「导入即校验」的后端实现 —— 与列表页渲染时用的是**同一套判定函数**
    （check_remark / check_piece_mismatch），保证「导入那一刻看到的红/粉标」
    和「刷新后看到的红/粉标」结论完全一致，不出现两套口径。

    为什么不落库（2026-10-09 拍板）：mismatch 是「备注与数量的算术关系」，
    由备注和数量两个字段**完全决定**，不落库也不会丢信息；反倒是落库会带来
    三页 × 迁移 × 备注一改就过期的维护成本。刷新时现算即可。

    写入每条 record 的字段（与列表页 item 字段同名，前端可直接消费）：
      - `mismatch`      : '' / 'info' / 'warn'   —— YPP 轨道（按码卖）
      - `piece_mismatch`: '' / 'info' / 'warn'   —— 件数换算轨道（纸类按件收）
      - `qty_invalid`   : bool                —— 数量本身非法
      - `unit_hint`     : str                 —— 辅助单位提示（支数换算）
      - `piece_hint`    : str                 —— 件数换算提示（如 "100张/件"）
      - `mismatch_detail`: dict | None        —— 期望/实际/差额，供前端 tooltip

    Args:
        records: 明细 dict 列表（原地修改后返回同一列表）
        units_cache: 预加载 product_units；None 时内部查一次 DB
        piece_convs: 预加载 piece_conversions；None 时内部查一次 DB

    Returns:
        传入的 records（原地已富化）
    """
    from models import ProductUnit, PieceConversion  # 延迟导入避免循环依赖

    if units_cache is None:
        units_cache = ProductUnit.get_all() or []
    if piece_convs is None:
        piece_convs = PieceConversion.get_all() or []

    for r in records:
        pn = r.get('product_name') or ''
        sp = r.get('specification') or ''
        qt = r.get('quantity')
        qt_raw = str(qt if qt is not None else '').strip()
        rk = r.get('remark') or ''
        unit = r.get('unit') or ''

        # ── 轨道①:YPP（按 y/码卖）──
        ypp = get_ypp(pn, sp, units_cache=units_cache)
        r['mismatch'] = check_remark(rk, qt_raw, ypp)
        r['unit_hint'] = calc_hint(qt_raw, ypp, unit=unit, remark=rk)

        # ── 轨道②:件数换算（纸类按件收）──
        conv = get_piece_conversion(pn, sp, cache=piece_convs)
        if conv:
            r['piece_hint'] = f"{conv['units_per_piece']}{conv['target_unit']}/件"
            r['piece_mismatch'] = check_piece_mismatch(rk, qt_raw, conv)
        else:
            r['piece_hint'] = ''
            r['piece_mismatch'] = ''

        # ── 数量合法性（独立标志）──
        r['qty_invalid'] = check_qty_invalid(qt_raw)

        # ── 轨道③:按重量计价（2026-10-14 简化方案）──
        # 复用 product_units 表的 is_usingweightforcounting + allowed_units 字段;
        # 配置在 /product-unit 页加,与 YPP(按码卖)同表两轨道。
        wc = _validate_weight_unit_for_record(r)
        r['weight_unit_invalid'] = wc['weight_unit_invalid']
        r['allowed_units'] = wc['allowed_units']
        r['weight_source'] = wc.get('weight_source')  # 'product_units' | None
        r['weight_spec_keyword'] = wc.get('weight_spec_keyword')  # 命中的 spec_keyword
        if wc['weight_unit_invalid'] and wc.get('weight_source'):
            detail_weight = {
                'rule': 'weight_unit',
                'label': f"按重量计价要求单位 ∈ {wc['allowed_units']}",
                'expected': '/'.join(wc['allowed_units']),
                'actual': wc['actual_unit'],
                'diff': None,
                'severity': 'warn',
            }
            if r.get('mismatch_detail'):
                r['mismatch_detail'].setdefault('sub_rules', []).append(detail_weight)
            else:
                r['mismatch_detail'] = detail_weight

        # ── 期望 vs 实际 明细，供前端 hover 显示差多少 ──
        detail = None
        try:
            actual = float(qt_raw)
        except (TypeError, ValueError):
            actual = None

        if r['mismatch'] and actual is not None:
            m_pieces = re.search(r'(\d+)支', rk)
            pieces = int(m_pieces.group(1)) if m_pieces else 0
            per_piece = None
            m1 = re.search(r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', rk)
            if m1:
                per_piece = float(m1.group(1))
            else:
                m2 = re.search(r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', rk)
                if m2:
                    per_piece = float(m2.group(2))
            no_mul = re.sub(r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', '', rk)
            no_mul = re.sub(r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', '', no_mul)
            loose = sum(float(x) for x in re.findall(r'(\d+(?:\.\d+)?)[yY码]', no_mul))
            ypp_eff = per_piece if per_piece is not None else ypp
            expected = pieces * ypp_eff + loose
            detail = {
                'rule': 'ypp',
                'label': 'YPP 规则（按码卖）',
                'pieces': pieces,
                'per_piece': per_piece,
                'loose': loose,
                'expected': round(expected, 2),
                'actual': actual,
                'diff': round(actual - expected, 2),
                'severity': r['mismatch'],
            }
        elif r['piece_mismatch'] and actual is not None:
            expected = calc_piece_quantity(rk, conv)
            if expected is not None:
                detail = {
                    'rule': 'piece',
                    'label': f"件数换算（{conv['units_per_piece']}{conv['target_unit']}/件）",
                    'expected': round(expected, 2),
                    'actual': actual,
                    'diff': round(actual - expected, 2),
                    'severity': r['piece_mismatch'],
                }
        elif r['qty_invalid']:
            detail = {
                'rule': 'qty_invalid',
                'label': '数量格式异常',
                'expected': None,
                'actual': qt_raw,
                'diff': None,
                'severity': 'warn',
            }

        r['mismatch_detail'] = detail

    return records


def summarize_import_validation(records):
    """汇总一批导入行的校验结果，供前端弹 toast 用。

    Returns:
        {'total': N, 'warn': N, 'info': N, 'qty_invalid': N,
         'weight_invalid': N, 'flagged': N}
    """
    total = warn = info = qty_invalid = weight_invalid = 0
    for r in records or []:
        total += 1
        # weight_unit_invalid 是 *额外* 维度,与 mismatch/piece_mismatch 可同时为 warn
        # 计入顶部 warn(权重最高)使前端能高亮。
        if (r.get('weight_unit_invalid')
                or r.get('mismatch') == 'warn'
                or r.get('piece_mismatch') == 'warn'):
            warn += 1
        elif r.get('mismatch') == 'info' or r.get('piece_mismatch') == 'info':
            info += 1
        if r.get('qty_invalid'):
            qty_invalid += 1
        if r.get('weight_unit_invalid'):
            weight_invalid += 1
    return {
        'total': total,
        'warn': warn,
        'info': info,
        'qty_invalid': qty_invalid,
        'weight_invalid': weight_invalid,
        'flagged': warn + info + qty_invalid + weight_invalid,
    }


def find_ypp_mismatches(records, units_cache=None):
    """扫一批明细,找出所有 YPP 规则冲突项(数量与备注支数+码数不匹配)。

    判定规则与 check_remark 一致:
      - 没 YPP 配置(is_usingyardforcounting=0 或 yards_per_piece<=0)→ 跳过
      - 备注里没有 "X支" → 跳过(无 YPP 校验对象)
      - check_remark 返回 '' → 一致,跳过
      - 返回 'info'/'warn' → 列入结果

    Args:
        records: 明细列表,每条需含 product_name/specification/quantity/unit/remark
                 可选含 order_pk/date/customer 用于结果展示
        units_cache: 预加载的 product_units 列表(避免循环查 DB),
                     元素需含 product_name/spec_keyword/yards_per_piece/is_usingyardforcounting
                     None 时内部查一次 DB。

    Returns:
        list[dict] 不匹配项明细,按 (severity desc, date desc, record_id) 排序
        每条:
          record_id, order_id, date, customer,
          product_name, specification, quantity, unit, remark,
          pieces, per_piece_yards (或 None), loose_yards, ypp,
          expected (round 2), actual (float|None), diff (round 2|None),
          severity ('info' / 'warn')
    """
    if units_cache is None:
        from models import ProductUnit  # 延迟导入避免循环
        units_cache = ProductUnit.get_all() or []

    def _ypp(pn, sp):
        sl = (sp or '').lower()
        if sl:
            for u in units_cache:
                if u['product_name'] != pn:
                    continue
                kw = u['spec_keyword']
                if kw and kw.lower() in sl:
                    if u['is_usingyardforcounting'] and u['yards_per_piece'] > 0:
                        return u['yards_per_piece'] / 100.0
                    return 0
        for u in units_cache:
            if u['product_name'] != pn:
                continue
            if not u['spec_keyword']:
                if u['is_usingyardforcounting'] and u['yards_per_piece'] > 0:
                    return u['yards_per_piece'] / 100.0
                return 0
        return 0

    mismatches = []
    for r in records:
        pn = r.get('product_name') or ''
        sp = r.get('specification') or ''
        qt = r.get('quantity') or ''
        rk = r.get('remark') or ''

        # 备注里没有 "X支" → 无 YPP 校验对象,跳过
        if not re.search(r'\d+支', rk):
            continue

        ypp = _ypp(pn, sp)
        if ypp <= 0:
            continue

        severity = check_remark(rk, qt, ypp)
        if severity == '':
            continue

        # 拆解期望值的组成,便于前端展示
        m_pieces = re.search(r'(\d+)支', rk)
        pieces = int(m_pieces.group(1))
        per_piece = None
        m1 = re.search(r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', rk)
        if m1:
            per_piece = float(m1.group(1))
        else:
            m2 = re.search(r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', rk)
            if m2:
                per_piece = float(m2.group(2))
        no_mul = re.sub(r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', '', rk)
        no_mul = re.sub(r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', '', no_mul)
        loose = sum(float(x) for x in re.findall(r'(\d+(?:\.\d+)?)[yY码]', no_mul))
        ypp_eff = per_piece if per_piece is not None else ypp
        expected = pieces * ypp_eff + loose

        try:
            actual = float(qt)
        except (TypeError, ValueError):
            actual = None
        diff = (actual - expected) if actual is not None else None

        mismatches.append({
            'record_id': r.get('id'),
            'order_id': r.get('order_pk'),
            'date': r.get('date') or '',
            'customer': r.get('customer') or '',
            'product_name': pn,
            'specification': sp,
            'quantity': qt,
            'unit': r.get('unit') or '',
            'remark': rk,
            'pieces': pieces,
            'per_piece_yards': per_piece,
            'loose_yards': loose,
            'ypp': ypp,
            'expected': round(expected, 2),
            'actual': actual,
            'diff': round(diff, 2) if diff is not None else None,
            'severity': severity,
        })

    # warn 排前,info 排后;同 severity 内日期倒序,再按 record_id
    sev_rank = {'warn': 0, 'info': 1}

    def _sort_key(m):
        sev = sev_rank.get(m['severity'], 9)
        # 日期 'YYYY-MM-DD' → int 比较,无日期当 0 排最后
        d_int = int(m['date'].replace('-', '')) if m['date'] else 0
        return (sev, -d_int, m['record_id'] or 0)

    mismatches.sort(key=_sort_key)
    return mismatches


# ── 日终盘点:手填单数 vs 系统单数的对账判定 ─────────────────────────
# 纸质出货单一天一张张开,单号 TD-YYYY-MM-DD-NNN 本身不连续(实测 09-16 最大
# 序号 017 但当天只有 7 单),光看单号编号判断不出少录了几单。日终时由用户
# 手填纸面单据总数,和系统里实际录入的单数当场对账。
#
# 判定口径(2026-10-26 与用户确认):
#   1) 比「单数」 —— 少录/多录都直接报出差值
#   2) 副提示「已录但没填明细」—— 录了单没录货,也算没录完
#   3) 副提示「已录但没锁定」—— 没走完点数流程
# 不做「单号序号断档」检测 —— 实测单号本身不连续,噪音太大。
#
# 本函数是纯计算,出货/入库/装柜三页可共用。


def compute_daily_check_status(system_total, manual_total,
                               empty_records=0, unlocked=0) -> dict:
    """算某一天的日终盘点状态。

    Args:
        system_total:  系统里当天实际录入的单数(int)
        manual_total:  用户手填的纸面单据总数;None = 还没盘点
        empty_records: 当天 0 条明细的空壳单数(int)
        unlocked:      当天未锁定的单数(int)

    Returns:
        dict {
            'status': 'unfilled' | 'ok' | 'short' | 'extra',
            'label':  给用户看的一句话,
            'gap':    差值(单数,正数表示还差几单;对上是 0),
            'flags':  ['empty_records', 'unlocked'] —— 副提示,不影响 status,
        }
    """
    system_total = int(system_total or 0)
    empty_records = int(empty_records or 0)
    unlocked = int(unlocked or 0)
    flags = []
    if empty_records > 0:
        flags.append('empty_records')
    if unlocked > 0:
        flags.append('unlocked')

    if manual_total is None:
        return {'status': 'unfilled', 'label': '未盘点', 'gap': 0, 'flags': flags}

    manual_total = int(manual_total)
    if manual_total < 0:
        manual_total = 0

    if system_total == manual_total:
        return {'status': 'ok', 'label': '✓ 对上', 'gap': 0, 'flags': flags}
    if system_total < manual_total:
        gap = manual_total - system_total
        return {'status': 'short', 'label': f'⚠️ 还差 {gap} 单没录',
                'gap': gap, 'flags': flags}
    gap = system_total - manual_total
    return {'status': 'extra', 'label': f'⚠️ 比手填多 {gap} 单',
            'gap': gap, 'flags': flags}


def summarize_remarks(records):
    """从一组明细里汇总备注支数、散码支数，以及辅助单位提示中的总支数。

    Args:
        records: 明细列表，每条需要有 'remark'、'unit_hint' 字段

    Returns:
        dict {
            'summary_pieces': int,        # 备注中 "X支" 的支数合计
            'summary_loose_pieces': int,   # 备注中散码出现次数
            'summary_unit_pieces': float,  # 辅助单位提示中提取的支数合计
        }
    """
    total_pieces = 0
    total_loose = 0
    total_unit_pieces = 0.0
    for item in records:
        remark = item.get('remark', '')
        if remark:
            m_pieces = re.search(r'(\d+)支', remark)
            if m_pieces:
                total_pieces += int(m_pieces.group(1))
            # 先抠掉 *Yy 形式(per_piece 码数,不是散码),再数剩下的 [Yy/码] 才是真散码
            # 与 check_remark 的 per_piece 提取规则同构,见 :182-229
            remark_no_mul = re.sub(
                r'(\d+(?:\.\d+)?)\s*[yY码]\s*\*\s*(\d+)支', '', remark
            )
            remark_no_mul = re.sub(
                r'(\d+)支\s*\*\s*(\d+(?:\.\d+)?)\s*[yY码]', '', remark_no_mul
            )
            total_loose += len(re.findall(r'\d+(?:\.\d+)?[yY码]', remark_no_mul))
        # 从辅助单位提示中提取支数（涵盖 unit=支 直接显示 + unit=y 换算后的结果）
        hint = item.get('unit_hint', '')
        if hint:
            m_hint = re.search(r'(\d+(?:\.\d+)?)支', hint)
            if m_hint:
                total_unit_pieces += float(m_hint.group(1))
    # 如果 total_unit_pieces 是整数，转为 int 显示
    if total_unit_pieces == int(total_unit_pieces):
        total_unit_pieces = int(total_unit_pieces)
    return {
        'summary_pieces': total_pieces,
        'summary_loose_pieces': total_loose,
        'summary_unit_pieces': total_unit_pieces,
    }


# 2026-09-18: 桶装商品(白乳胶/喷胶/万能胶 等,unit='桶') 也需要清点核对,
# 加进白名单后 quantity 即目标桶数;同时也是 placement_match 比对口径的基础。
_COUNTABLE_UNITS = frozenset({'支', '令', '张', '桶'})


def is_countable_unit(unit):
    """单位是否可按 quantity 整数兜底作为 placement 期望值。

    True ⇒ 该单位下,quantity 本身就是点数目标值(用于 compute_placement_expected_zhi 兜底)。
    计数单位(支/桶/令/张)走 quantity;连续单位(kg/y/码) 不走(浮点计数无意义)。
    """
    return (unit or '').strip() in _COUNTABLE_UNITS


def compute_placement_expected_zhi(remark, quantity_str, unit):
    """按 record 计算 placement 期望支数与是否有支目标。

    规则(2026-09-03 placement 期望值兜底;2026-09-09 扩展到令/张;
         2026-09-18 扩展到桶):
      1. 先按 remark 解析所有「X支」之和。
      2. 若 remark 无「X支」且 unit 属于可数单位(支/令/张/桶):
           用 float(quantity_str) 兜底作为 expected_zhi, has_zhi=True。
           (quantity 解析失败或 ≤0 → 兜底失效, has_zhi=False。)
           — 拷贝纸(令)/日本纸(张)/桶装胶水(银/白乳胶 等) 的 quantity
              本身就是点数目标值。
      3. 否则沿用 remark 解析结果。

    Returns:
        (expected_zhi: float, has_zhi: bool)

    Note:
        - expected_zhi 始终以 float 返回(便于跨订单统一比较)
        - 整数 expected_zhi 仍以 33.0 形式返回(数值本身是整数)
        - 模板如需去小数点,用 `{{ '%g' % value }}` Jinja 格式符
        - 单位标签(支/令/张)由前端 placement_count.js 从 tr[data-count-unit] 读取,
          后端只管数值口径,不掺单位文字。
    """
    remark = remark or ''
    qty_str = (quantity_str or '').strip()

    # 1. 按原口径解析 remark 中的「X支」
    zhi_m = list(re.finditer(r'(\d+)\s*支', remark))
    remark_zhi = sum(int(x.group(1)) for x in zhi_m)
    has_remark_zhi = len(zhi_m) > 0

    # 2. 兜底:unit 属于可数单位 且备注无支数 → 用 quantity
    #    (拷贝纸=令 / 日本纸=张 / 桶装胶水=桶,quantity 即清点目标值)
    if not has_remark_zhi and is_countable_unit(unit):
        try:
            qty_val = float(qty_str)
        except (ValueError, TypeError):
            qty_val = 0.0
        if qty_val > 0:
            return float(qty_val), True
        return 0.0, False

    # 3. 沿用 remark 解析结果
    return float(remark_zhi), has_remark_zhi


# =====================================================================
#  件数换算（件 → 张/只/令）
# =====================================================================

def extract_pieces_from_remark(remark):
    """从备注提取件数 + 散装张数。

    支持格式:
      "5件"             → pieces=5, loose=0
      "5件+20张"        → pieces=5, loose=20     # 5件按规格折算 + 20张散
      "5件*100张+20张"   → pieces=5, per_piece_override=100, loose=20  (乘形式+加形式)
                            (但当前用法多见 "5件" 配 piece_conversions 表, 暂不强支持 * 形式)

    Returns:
        dict {pieces, loose, per_piece_override} 或 None (无 "件" 字)
        per_piece_override: 当备注里用 * 指定每件张数时 (如 "5件*100张"), 用它替代
                          piece_conversions 表的 units_per_piece
    """
    if not remark:
        return None
    m = re.search(r'(\d+)件', remark)
    if not m:
        return None
    pieces = int(m.group(1))

    per_piece_override = None
    # 乘法: "5件*100张" 或 "100张*5件"
    m_mul1 = re.search(r'(\d+)件\s*\*\s*(\d+(?:\.\d+)?)\s*张', remark)
    m_mul2 = re.search(r'(\d+(?:\.\d+)?)\s*张\s*\*\s*(\d+)件', remark)
    if m_mul1:
        per_piece_override = float(m_mul1.group(2))
    elif m_mul2:
        per_piece_override = float(m_mul2.group(1))

    # 把 * 形式整段抠掉, 剩下的 [+Zz / 裸 Zz] 才是散装张数
    no_mul = re.sub(r'(\d+)件\s*\*\s*(\d+(?:\.\d+)?)\s*张', '', remark)
    no_mul = re.sub(r'(\d+(?:\.\d+)?)\s*张\s*\*\s*(\d+)件', '', no_mul)
    loose = sum(float(m) for m in re.findall(r'(\d+(?:\.\d+)?)张', no_mul))

    return {'pieces': pieces, 'loose': loose, 'per_piece_override': per_piece_override}


def _match_piece_in_cache(product_name, spec, cache):
    """在预加载的 piece_conversions 列表中两轮匹配。

    与 _match_unit_in_cache 行为一致：
    1. 优先匹配 spec_keyword 在 spec 中出现的行
    2. 兜底取 spec_keyword 为空的默认行
    """
    spec_lower = (spec or '').lower()
    if spec_lower:
        for pc in cache:
            if pc['product_name'] != product_name:
                continue
            kw = pc['spec_keyword']
            if kw and kw.lower() in spec_lower:
                return pc
    for pc in cache:
        if pc['product_name'] != product_name:
            continue
        if not pc['spec_keyword']:
            return pc
    return None


def get_piece_conversion(product_name, spec, cache=None):
    """查询件数换算规则。

    Args:
        product_name: 商品名
        spec: 规格字符串
        cache: 预加载的 piece_conversions 列表（避免循环查 DB），
               元素需有 product_name / spec_keyword / units_per_piece / target_unit 字段

    Returns:
        dict 或 None
    """
    from models import PieceConversion
    if cache is not None:
        return _match_piece_in_cache(product_name, spec, cache)
    return PieceConversion.get_match(product_name, spec)


def calc_piece_quantity(remark, conversion):
    """备注'X件' → 期望数量 X × units_per_piece (+ 散装张数)。

    Args:
        remark: 备注字符串
        conversion: get_piece_conversion 返回的 dict (含 units_per_piece)

    Returns:
        float 期望数量，或 None（备注无件数或无换算规则）
    """
    parsed = extract_pieces_from_remark(remark)
    if parsed is None or conversion is None:
        return None
    per_piece = parsed.get('per_piece_override') or conversion['units_per_piece']
    return parsed['pieces'] * per_piece + parsed['loose']


def check_piece_mismatch(remark, quantity_str, conversion):
    """校验备注件数 + 散装张数 vs 实际数量。

    规则（与 check_remark 对齐）:
        expected = 件数 × 每件张数 + 散装张数
        偏差 ≤ 0.01 → ''
        1 件偏差 → 'info' (粉)
        多件偏差 → 'warn' (红)

    Returns:
        '' / 'info' / 'warn'
    """
    parsed = extract_pieces_from_remark(remark)
    if parsed is None or conversion is None:
        return ''
    per_piece = parsed.get('per_piece_override') or conversion['units_per_piece']
    expected = parsed['pieces'] * per_piece + parsed['loose']
    try:
        actual = float(quantity_str)
    except (ValueError, TypeError):
        return ''
    if abs(expected - actual) <= 0.01:
        return ''
    return 'info' if parsed['pieces'] == 1 else 'warn'


# ── 图片内容安全校验 ─────────────────────────────────
# 三层防御:扩展名白名单 + 文件大小 + magic bytes + Pillow 真实解码
# 拒绝伪装文件(如 .exe 改后缀 .png、PNG header 后跟随机字节)

from PIL import Image, UnidentifiedImageError

_ALLOWED_IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp'}
_MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10MB
# 各扩展名对应的 magic bytes 头部(只读前 12 字节就够区分)
_MAGIC_SIGNATURES = {
    '.png':  [b'\x89PNG\r\n\x1a\n'],
    '.jpg':  [b'\xff\xd8\xff'],
    '.jpeg': [b'\xff\xd8\xff'],
    '.gif':  [b'GIF87a', b'GIF89a'],
    '.webp': [b'RIFF'],  # WebP 文件头 12 字节为 RIFF....WEBP
    '.bmp':  [b'BM'],
}


def _check_magic(filepath, ext):
    """读前 12 字节,验证 magic bytes 与扩展名匹配。"""
    sigs = _MAGIC_SIGNATURES.get(ext)
    if not sigs:
        return  # 无 sig 时不拦(扩展名已白名单)
    try:
        with open(filepath, 'rb') as f:
            head = f.read(12)
    except OSError:
        raise ValueError("无法读取文件")
    if not any(head.startswith(s) for s in sigs):
        raise ValueError(f"文件内容不是有效的 {ext} 图片(magic bytes 不匹配)")


def _check_pillow(filepath):
    """Pillow 真实解码 → 截断/损坏的图会抛 UnidentifiedImageError。"""
    try:
        with Image.open(filepath) as im:
            im.verify()  # verify 不解码像素,只校验结构
    except (UnidentifiedImageError, OSError, SyntaxError) as e:
        raise ValueError(f"文件不是可识别的图片(Pillow 解码失败: {e})")


def validate_image_content(filepath):
    """校验已落盘文件是否为合法图片(扩展名 + 大小 + magic + Pillow)。"""
    if not filepath or not os.path.exists(filepath):
        raise ValueError("文件不存在")
    ext = os.path.splitext(filepath)[1].lower()
    if ext not in _ALLOWED_IMAGE_EXTS:
        raise ValueError(f"不支持的图片格式: {ext}")
    size = os.path.getsize(filepath)
    if size == 0:
        raise ValueError("空文件")
    if size > _MAX_IMAGE_BYTES:
        raise ValueError(f"文件过大(>{_MAX_IMAGE_BYTES // 1024 // 1024}MB)")
    _check_magic(filepath, ext)
    _check_pillow(filepath)
    return True


def check_uploaded_image(file_storage):
    """校验上传的 FileStorage,返回扩展名(含 .)。

    三层防御:扩展名 + 大小 + magic bytes(读前 12 字节,不全量加载)。
    Pillow 真实解码留到落盘后的 validate_image_content 里做。
    """
    if not file_storage or not file_storage.filename:
        raise ValueError("未选择文件")
    ext = os.path.splitext(file_storage.filename)[1].lower()
    if ext not in _ALLOWED_IMAGE_EXTS:
        raise ValueError(f"不支持的图片格式: {ext}")
    # 大小(靠 seek+length,不读全文)
    file_storage.seek(0, os.SEEK_END)
    size = file_storage.tell()
    file_storage.seek(0)
    if size > _MAX_IMAGE_BYTES:
        raise ValueError(f"文件过大(>{_MAX_IMAGE_BYTES // 1024 // 1024}MB)")
    # magic bytes(读前 12 字节)
    head = file_storage.read(12)
    file_storage.seek(0)
    sigs = _MAGIC_SIGNATURES.get(ext, [])
    if sigs and not any(head.startswith(s) for s in sigs):
        raise ValueError(f"文件内容不是有效的 {ext} 图片(magic bytes 不匹配)")
    return ext


# =====================================================================
#  标签图片 OCR 匹配（方案 A：只打徽章，不改数据）
# =====================================================================

def _normalize_for_match(text):
    """归一化：全角→半角、码→y、去空白/标点、转小写。"""
    if not text:
        return ''
    out = []
    for ch in text:
        code = ord(ch)
        if code == 0x3000:            # 全角空格
            code = 0x20
        elif 0xFF01 <= code <= 0xFF5E:  # 全角 ASCII
            code -= 0xFEE0
        out.append(chr(code))
    s = ''.join(out).lower()
    s = s.replace('码', 'y')
    s = re.sub(r'[\s\-_/、，,。.·:：;；()（）\[\]【】#＃*]+', '', s)
    return s


def detect_bg_color(filepath):
    """检测商品标签图片的背景色(4 边角采样,取最暗角判断)。

    用于"黑磅布三文治""白磅布三文治"等标签上不写颜色的品类:
    从图片 4 角塑料布区域推断实物颜色,作为元数据供下游比对使用
    (ocr_pipeline 末尾 append "[标签背景: 黑色/白色]" 后缀,不直接污染 OCR 文本)。

    实现细节 (2026-08-19 改进):
      - 4 角采样:左上 / 右上 / 左下 / 右下,每角取边长 1/8 的矩形 (避开中心标签)
      - 用灰度图, 每角算 ImageStat 均值
      - 取 4 角的 min 作为整体判定输入 (任一角为深色即偏向 black)
      - 黑色塑料布 (min < 70)  -> 'black'   → 实物是"黑磅布三文治"
      - 白色塑料布 (min > 100) -> 'white'   → 实物是"白磅布三文治"
      - 中性灰 (70-100)        -> None      → 放弃推断避免误判

    阈值与原 4×4 网格算法保持一致 (70 / 100), 保证现有 image.bg_color 不漂移。

    Returns:
        'black', 'white', 或 None.
    """
    try:
        from PIL import Image, ImageStat
        img = Image.open(filepath).convert('L')
        w, h = img.size
        # 4 角采样区域大小:边长的 1/8 (小一些更"纯",但太小易采到边)
        size_x = max(8, w // 8)
        size_y = max(8, h // 8)
        corners = [
            (0, 0, size_x, size_y),                          # 左上
            (w - size_x, 0, w, size_y),                      # 右上
            (0, h - size_y, size_x, h),                      # 左下
            (w - size_x, h - size_y, w, h),                  # 右下
        ]
        samples = [ImageStat.Stat(img.crop(c)).mean[0] for c in corners]
        # 取最暗角 (4 角中, 最暗那角更代表深色塑料布; 任一角深即偏 black)
        dark = min(samples)
        if dark < 70:
            return 'black'
        if dark > 100:
            return 'white'
        return None
    except Exception:
        return None


def _char_tokens(s):
    """把连续字符串按字符切成空格分隔的 token 串，供 token_set_ratio 无视顺序比较。"""
    return ' '.join(list(s))


def match_label_to_row(ocr_text, product_name, specification=''):
    """标签 OCR 文本 vs 本行 品名+规格 的模糊匹配（品名为主 + 规格加分）。

    判定口径（2026-12-15 第 2 批正确性收口）：
      - 规格存在且未命中（spec_score < 60）→ **最高只能黄牌**，不给绿牌。
      - 绿牌 = 「已核对无误」；品名对而规格错仍是待确认。

    Returns:
        (status, score, reason): status ∈ {'green', 'yellow', 'red'},
                                score ∈ 0.0~100.0,
                                reason: 中文判定依据,前端 hover 提示用
                                        统一前缀"本地模糊匹配"与 DeepSeek 区分。
    """
    text = _normalize_for_match(ocr_text)
    name = _normalize_for_match(product_name)
    spec = _normalize_for_match(specification)
    if not text or not name:
        return ('red', 0.0, '本地模糊匹配失败: 标签或品名为空')

    # 品名：字符级 token_set_ratio（无视顺序）与 partial_ratio（容忍目标只是文本的一段）取大
    name_score = max(
        fuzz.token_set_ratio(_char_tokens(name), _char_tokens(text)),
        fuzz.partial_ratio(name, text),
    )
    score = float(name_score)

    # 规格加分：命中则往上抬（最多约 +15，封顶 100）
    spec_score = 0.0
    if spec:
        spec_score = fuzz.partial_ratio(spec, text)
        score = min(100.0, name_score + spec_score * 0.15)

    # 2026-12-15 正确性收口（第 2 批）—— 规格不符**不得判绿**。
    # 旧逻辑：规格只加分、从不扣分 →「品名对、规格错」（如把 0.8黑 当成 1.2白）
    #   照样 name_score≈90 ≥85 → 打绿牌 = 替用户确认了没核对过的货。
    #   生产库当时已存在 5 条这类错绿牌（image 2785/3156/3832/3887/10448）。
    # 口径（与 ERP 审单一致）：绿牌 = 「已核对无误」；关键字段有一项没对上
    #   就只能是待确认（黄牌），由人工 ✓ 确认后再生效。
    # ⚠️ 只改**结论**，不改 score 数值 —— score 是相似度（客观），status 是结论（业务）。
    spec_miss = bool(spec) and spec_score < 60
    if spec_miss:
        score = min(score, float(name_score))   # 规格加分作废

    if score >= 85 and not spec_miss:
        status = 'green'
    elif score >= 60:
        status = 'yellow'
    else:
        status = 'red'

    # 构造中文 reason: "本地模糊匹配 92分 (品名命中, 规格命中)"
    score_str = f'{score:.0f}'
    name_hit = '命中' if name_score >= 60 else '未命中'
    parts = [f'品名{name_hit}']
    if spec:
        spec_hit = '命中' if spec_score >= 60 else '未命中'
        parts.append(f'规格{spec_hit}')
    reason = f'本地模糊匹配 {score_str}分 ({", ".join(parts)})'
    # 本来够绿但被规格不符拦下来 → 明确告诉用户为什么不是绿牌
    if spec_miss and name_score >= 85:
        reason += ' [规格不符,不予判绿]'

    return (status, score, reason)


# =====================================================================
#  用户上传时的旋转（移动端拍照方向修正）
# =====================================================================
from io import BytesIO
from PIL import Image

_VALID_ROTATIONS = (0, 90, 180, 270)


def apply_user_rotation(filepath: str, rotate_deg) -> str:
    """按 rotate_deg 旋转已落盘图片；deg=0/None 时原样返回 filepath。非法值抛 ValueError。

    - 移动端拍照上传时常常方向不对（横屏拍竖屏单据），前端拿 EXIF 算出 rotate_deg 一起 POST。
    - 校验合法值集合 {0, 90, 180, 270}；非法值抛 ValueError，由调用方转 400。
    - 直接覆盖原文件，不改路径（保持 ShippingImage.file_path 不变）。
    - PIL 的 rotate 顺时针为正，这里取负号使用户视角的"右旋 90°"对应 PIL 顺时针 90°，
      这样前端传 90 表示"把图往右转 90°"，与常见 UX 一致。
    """
    try:
        deg = int(rotate_deg) if rotate_deg is not None else 0
    except (TypeError, ValueError):
        raise ValueError("方向参数非法")
    if deg not in _VALID_ROTATIONS:
        raise ValueError("方向参数非法")
    if deg == 0:
        return filepath
    img = Image.open(filepath)
    if img.mode != "RGB":
        img = img.convert("RGB")
    rotated = img.rotate(-deg, expand=True)
    rotated.save(filepath)
    return filepath


# =====================================================================
#  按重量计价的单位校验（2026-10-14 简化方案）
# =====================================================================
#
# 复用 product_units 表的两列,与 YPP(按码卖)同表两轨道:
#   - is_usingyardforcounting=1 → YPP 校验
#   - is_usingweightforcounting=1 → 「按重量」单位白名单校验
# 配置在 /product-unit 页面加;校验走 ProductUnit.get_match 双轮匹配。
#
# 行为契约:
#   - 命中 is_usingweightforcounting=1 的行 → 比对 allowed_units 白名单
#   - 未命中 或 is_usingweightforcounting=0 → 跳过本轨道,不影响其他校验
#   - 空 unit / 不在白名单 → weight_unit_invalid=True
# ────────────────────────────────────────────────────────────────────
import json as _json_for_weight


def _parse_allowed_units(raw):
    """解析 allowed_units 字段:支持 JSON 数组 '["kg","斤"]' 或逗号分隔 'kg,斤'。"""
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    # JSON 优先
    if s.startswith('['):
        try:
            arr = _json_for_weight.loads(s)
            if isinstance(arr, list) and arr:
                return [str(x).strip() for x in arr if str(x).strip()]
        except Exception:
            pass
    # 兜底:逗号 / 顿号 / 全半角空格分隔
    parts = [p.strip() for p in s.replace('、', ',').replace(' ', ',').replace('　', ',').split(',') if p.strip()]
    return parts or None


def get_weight_allowed_units(product_name, spec, units_cache=None):
    """返回 frozenset({'kg','斤'}) 或 None。

    复用 _match_unit_in_cache 的两轮匹配(先 spec_keyword 命中 → 兜底默认行),
    只在匹配行 is_usingweightforcounting=1 时返回 allowed_units 解析结果。
    """
    if units_cache is None:
        from models import ProductUnit  # 延迟导入
        units_cache = ProductUnit.get_all() or []
    matched = _match_unit_in_cache(product_name or '', spec or '', units_cache)
    if not matched or not matched.get('is_usingweightforcounting'):
        return None
    units = _parse_allowed_units(matched.get('allowed_units'))
    if not units:
        return None
    return frozenset(units)


def _validate_weight_unit_for_record(record, units_cache=None):
    """校验一条明细的 unit 是否在 product_units 允许集内。

    Returns:
        {weight_unit_invalid: bool, allowed_units: list[str], actual_unit: str,
         weight_source: 'product_units' | None,
         weight_spec_keyword: str | None}
    """
    pn = (record.get('product_name') or '').strip()
    sp = (record.get('specification') or '').strip()
    actual = (record.get('unit') or '').strip()
    allowed = get_weight_allowed_units(pn, sp, units_cache=units_cache)
    empty = {
        'weight_unit_invalid': False,
        'allowed_units': [],
        'actual_unit': actual,
        'weight_source': None,
        'weight_spec_keyword': None,
    }
    if allowed is None:
        return empty
    invalid = (actual not in allowed) or (not actual)
    return {
        'weight_unit_invalid': invalid,
        'allowed_units': sorted(allowed),
        'actual_unit': actual,
        'weight_source': 'product_units',
        'weight_spec_keyword': None,
    }


# =====================================================================
#  仓库抽取 / 同仓库流转禁止(2026-10-21)
# =====================================================================
#
# 出货订单默认是 芙蓉仓 → 田心仓,如果 AI 识别的订单图片在 OCR 文本里同时出现
# 「发货仓库 / 收货仓库」两个标签且规范化后相等,就是「同仓流转」——没有真实
# 货物位移,只是凭空记一笔账,容易导致虚增库存/出库数据。
# 此处只依赖 ocr_text(PaddleOCR 抽出的原文)做正则解析,不动 LLM prompt;
# moonshot / 纯 paddleocr 引擎(没有 ocr_text)跳过本检查。

# 字面常量用 \uXXXX 转义避免编辑/落盘被全角字符吞掉。下列码位对照:
#   全角冒号 U+FF1A 全角逗号 U+FF0C 全角分号 U+FF1B 中文句号 U+3002
#   全角空格 U+3000 顿号 U+3001 直角引号「 U+300C / 」 U+300D
#   弯引号 LEFT U+201C / RIGHT U+201D / LEFT' U+2018 / RIGHT' U+2019
#   全角小括号（ U+FF08 / ） U+FF09 方头括号【 U+3010 / 】 U+3011

_LABEL_TAIL_FROM = (
    r'(?:发货仓库|出货仓库|调出仓库|from\s*warehouse|ship\s*from)'
)
_LABEL_TAIL_TO = (
    r'(?:收货仓库|目的仓库|调入仓库|到货仓库|to\s*warehouse|ship\s*to)'
)
# 冒号 class 同时含全角 U+FF1A 和半角 :
_COLON_CLASS = r'[:：]'
# label 两边可能被 OCR 加 【】()（） 等包起来,允许这些修饰符紧贴 label
_LABEL_WRAP_PREFIX = r'[\s\[\]【】()（）]*'
_LABEL_WRAP_SUFFIX = r'[\s\[\]【】()（）]*'
# 值:非空白连续字符 + 长度上限 8(覆盖常用仓库名:芙蓉仓/田心仓/武汉中心仓A区 等)
# 不含空白,避免 OCR 同行布局里把下一段标签(录单日期/单据编号/摘要…)吃进来;
# 真要 "芙 蓉 仓" 之类的 OCR 断字,会被切成 "芙" 单字,后续 is_same_warehouse
# 仍能正确比较(不需要精确提取,只需正确判断同/异)
_VALUE = r'([^\s,;/\。，；]{1,8})'

_RE_FROM_WAREHOUSE = re.compile(
    _LABEL_WRAP_PREFIX + _LABEL_TAIL_FROM + _LABEL_WRAP_SUFFIX
    + r'\s*' + _COLON_CLASS + r'\s*' + _VALUE,
    re.IGNORECASE,
)
_RE_TO_WAREHOUSE = re.compile(
    _LABEL_WRAP_PREFIX + _LABEL_TAIL_TO + _LABEL_WRAP_SUFFIX
    + r'\s*' + _COLON_CLASS + r'\s*' + _VALUE,
    re.IGNORECASE,
)

# 仓库名两侧常见包装符号 + 空白 + 标点(用 set 形式,strip() 不支持 set;改成 str)
# 顺序无意义,str.strip() 会按字符去两侧任意匹配。
_WAREHOUSE_TRIM_CHARS = (
    ' '            # 半角空格
    '\t\r\n'       # 各种 ASCII 空白
    '　'       # 全角空格
    '“”' # 双弯引号 LEFT/RIGHT
    '‘’' # 单弯引号 LEFT/RIGHT
    '「」' # 直角引号「 / 」
    '【】' # 方头括号【 / 】
    '（）' # 全角小括号（ / ）
    '()'           # 半角小括号
    '、'       # 顿号 、
    ',.;'          # 半角 , ; .
    '。，；'  # 中文句号 + 全角 , ;
    ':/'           # 半角 : /
    '：'       # 全角冒号(防值里残留)
    '"\'\''        # 半角直引号 + apostrophe
)


def extract_warehouses_from_ocr(ocr_text):
    """从 OCR 原文抽「发货仓库 / 收货仓库」标签值。

    返回 (from_wh, to_wh) 二元组;任一标签缺失则对应位置返回空字符串。
    输入兼容 None / 非字符串 / 空字符串。
    """
    if not ocr_text or not isinstance(ocr_text, str):
        return ('', '')
    from_wh = to_wh = ''
    m_from = _RE_FROM_WAREHOUSE.search(ocr_text)
    if m_from:
        from_wh = m_from.group(1).strip().strip(_WAREHOUSE_TRIM_CHARS).strip()
    m_to = _RE_TO_WAREHOUSE.search(ocr_text)
    if m_to:
        to_wh = m_to.group(1).strip().strip(_WAREHOUSE_TRIM_CHARS).strip()
    return (from_wh, to_wh)


def normalize_warehouse(name):
    """仓库名规范化(全角字母→半角 + 小写、去空白、抠尾标点)。

    仅用于相等比较,不做业务真值校验。
    """
    if not name:
        return ''
    s = str(name).strip()
    if not s:
        return ''
    # 中英文全角空格统一去掉(「芙蓉 仓」「芙蓉　仓」都看成「芙蓉仓」)
    s = s.replace('　', '').replace(' ', '').replace('\t', '')
    # 半角化的字母小写化(全角Ａ-Ｚ / ａ-ｚ → a-z)
    out = []
    for ch in s:
        cp = ord(ch)
        if 0xFF21 <= cp <= 0xFF3A:        # full-width A-Z
            out.append(chr(cp - 0xFEE0).lower())
        elif 0xFF41 <= cp <= 0xFF5A:      # full-width a-z
            out.append(chr(cp - 0xFEE0).lower())
        elif 'A' <= ch <= 'Z':            # ASCII A-Z
            out.append(ch.lower())
        else:
            out.append(ch)
    # 抠掉尾部常见标点
    while out and out[-1] in ',.;' or (out and out[-1] in '。，；、'):
        out.pop()
    return ''.join(out)


def is_same_warehouse(from_wh, to_wh):
    """两个仓库名规范化后是否相等(任一为空 → False)。

    出货订单「同仓流转」就靠此函数拦截。
    """
    a = normalize_warehouse(from_wh)
    b = normalize_warehouse(to_wh)
    return bool(a) and bool(b) and a == b


def extract_warehouses_from_result(result):
    """从引擎识别结果里拿发货/收货仓库(统一入口,三页 + 五引擎共用)。

    取值优先级:
      1. LLM 直接吐的 from_warehouse / to_warehouse 字段(moonshot 走这条)
      2. ocr_text 正则兜底(deepseek / paddleocr_minimax / paddleocr 走这条)

    返回 (from_wh, to_wh),缺失一侧则该侧为空字符串。
    """
    if not isinstance(result, dict):
        return ('', '')
    fw = str(result.get('from_warehouse') or '').strip()
    tw = str(result.get('to_warehouse') or '').strip()
    if fw and tw:
        return (fw, tw)
    ocr_text = result.get('ocr_text') or ''
    if not ocr_text:
        return (fw, tw)
    a, b = extract_warehouses_from_ocr(ocr_text)
    return (fw or a, tw or b)


def check_same_warehouse(result, biz_label='出货订单'):
    """判定识别结果是否为「同仓库流转」,是则返回 (error, hint, fw, tw)。

    出货订单默认是芙蓉仓 → 田心仓;发货仓库与收货仓库相同时没有真实货物
    位移,只记一笔账会虚增出入库数据,必须拦下。三页(出货/入库/装柜)共用
    本函数,文案只在 biz_label 上区分,避免三份复制。

    Args:
        result: 引擎 recognize() 的返回 dict
        biz_label: 业务名(出货订单/入库单/装柜单),用于文案

    Returns:
        None → 未检出同仓流转(无仓库字段 / 只有一侧 / 两侧不同),放行
        (error, hint, fw, tw) → 检出,error/hint 可直接进 jsonify 响应体
    """
    fw, tw = extract_warehouses_from_result(result)
    if not (fw and tw) or not is_same_warehouse(fw, tw):
        return None
    error = f'{biz_label}禁止同仓库流转:检测到发货仓库与收货仓库都是「{fw}」'
    hint = (f'{biz_label}默认是芙蓉仓 → 田心仓,同仓库不允许。'
            '请检查单据是否录错,或确认这份单据不该走本流程'
            '(同仓调拨请改用另一侧的流程或作废)。')
    return (error, hint, fw, tw)


def check_reversed_warehouse(result, biz_label='出货订单'):
    """判定识别结果是否为「田心仓 → 芙蓉仓」反向流转,是则返回 (error, hint, fw, tw)。

    出货订单正常方向固定为芙蓉仓 → 田心仓。2026-12-22 用户拍板:反向流转
    只做醒目预警,不阻断明细添加(与 check_same_warehouse 的硬拦截不同)。
    当前只在出货蓝图 ai-recognize 调用,入库/装柜口径不变。

    返回 None 表示未检出(缺字段 / 非田心→芙蓉 / 空格标点差异已归一化)。
    """
    fw, tw = extract_warehouses_from_result(result)
    if normalize_warehouse(fw) != '田心仓' or normalize_warehouse(tw) != '芙蓉仓':
        return None
    error = f'{biz_label}仓库方向不对:检测到发货仓库「{fw}」、收货仓库「{tw}」'
    hint = (f'{biz_label}正常应为芙蓉仓 → 田心仓。'
            '请检查单据是否录错,确认后再把明细加入订单。')
    return (error, hint, fw, tw)


# 公开别名(去掉下划线,供订单蓝图外部导入)
validate_weight_unit = _validate_weight_unit_for_record


# =====================================================================
#  回力胶 / 弹力胶单位 y 预警(2026-12-24, 2026-12-25 补空单位)
# =====================================================================
# 这类卷材在商品档案里 base_unit='码'、aux_unit='1支=XX码',订单明细默认
# 单位应为「支」。若 AI 识别单据把单位抽成 y(或码/yard),很可能是开错单,
# 但库里确实存在合法按 y 开单的历史行(如 C黑回力胶80度 220y,备注 2支*110y),
# 所以只做醒目预警、不阻断添加明细。
# 2026-12-25 实测订单 TD-2026-12-21-012:OCR/LLM 把「65度A级白色」的单位
# 输出为空字符串(提示词规定"没识别到就留空,不能猜填"),前端下拉默认选中「支」,
# 表面看就像把 y 静默换成了支。空单位同样需要醒目预警,提示人工核对。

RUBBER_UNIT_NAME_KEYWORDS = ('回力胶', '弹力胶', '65度', '白卷')
RUBBER_UNIT_Y_VALUES = frozenset({'y', 'ys', 'yd', 'yds', 'yard', 'yards', '码'})


def check_rubber_unit_y_warning(result):
    """检出识别结果中「回力胶/弹力胶类产品单位是 y 或未识别到」的明细行。

    Args:
        result: ai-recognize 的识别结果 dict,含 items 列表。

    Returns:
        list[dict] 命中行(含 product_name/specification/quantity/unit/unit_reason),
        未命中返回 None。unit_reason 为 'y' 或 'empty'。
        只依赖识别结果本身,不查库、不改写 items,不落库。
    """
    if not isinstance(result, dict) or not result.get('success'):
        return None
    items = result.get('items')
    if not isinstance(items, list):
        return None
    hits = []
    for item in items:
        if not isinstance(item, dict):
            continue
        pn = str(item.get('product_name') or '').strip()
        if not any(k in pn for k in RUBBER_UNIT_NAME_KEYWORDS):
            continue
        unit = str(item.get('unit') or '').strip()
        if not unit:
            reason = 'empty'
        elif unit.lower() in RUBBER_UNIT_Y_VALUES:
            reason = 'y'
        else:
            continue
        hits.append({
            'product_name': pn,
            'specification': str(item.get('specification') or '').strip(),
            'quantity': str(item.get('quantity') or '').strip(),
            'unit': unit,
            'unit_reason': reason,
        })
    return hits or None


def attach_rubber_unit_y_warning(result):
    """命中时给识别结果原地附加 unit_warning;未命中原样返回。三页端点共用。"""
    hits = check_rubber_unit_y_warning(result)
    if hits:
        result['unit_warning'] = {'type': 'rubber_unit_y', 'rows': hits}
    return result


def save_ai_recognize_debug_image(img_bytes, original_name='', page='shipping'):
    """把 ai-recognize 上传的整单截图留档到 upload/ai-recognize-debug/YYYY-MM/。

    用于排查 PaddleOCR 提字漏字(如表格单位列单字「码」「张」未检出),
    **不写 shipping_images 等订单图片表**,不影响订单图片列表与库存。
    """
    import hashlib
    ext = os.path.splitext(original_name or '')[1].lower()
    if ext not in ('.png', '.jpg', '.jpeg', '.webp', '.gif'):
        ext = '.png'
    folder = os.path.join(UPLOAD_ROOT, 'ai-recognize-debug',
                          datetime.now().strftime('%Y-%m'))
    try:
        os.makedirs(folder, exist_ok=True)
        stamp = datetime.now().strftime('%H%M%S_%f')[:12]
        digest = hashlib.md5(img_bytes).hexdigest()[:8]
        path = os.path.join(folder, '%s_%s_%s%s' % (page, stamp, digest, ext))
        with open(path, 'wb') as f:
            f.write(img_bytes)
        logging.getLogger('ocr.engine').info('AI识别原图留档: %s', path)
        return path
    except Exception as e:
        logging.getLogger('ocr.engine').warning('AI识别原图留档失败(不影响识别): %s', e)
        return None
