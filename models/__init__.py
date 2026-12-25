"""丰源工作台 - 数据模型包

业务模型按领域分文件组织在子模块中，这里统一 re-export 保持兼容：
    from models import ShippingOrder  # 仍然可用
"""
from ._db import get_db
from ._init import init_db
from .basic import WorkLog, ErrorLog, TodoItem, VehicleMaintenance, VehicleMaintenanceImage
from .fire_check import FireCheck, FireCheckImage
from .utility_patrol import UtilityPatrol, UtilityPatrolImage
from .notice import Notice, NoticeImage
from .orders import (
    ShippingOrder, ShippingRecord, ShippingImage, PlacementImage,
    InboundOrder, InboundRecord, InboundImage, InboundPlacementImage,
    LoadingOrder, LoadingOrderRecord, LoadingOrderImage, LoadingPlacementImage,
    UnifiedSearch, OcrMatchEvent,
)
from .point_count import PointCountSession, PointCountImage
from .stock import StockOutItem
from .products import ProductUnit, ProductCategory, Product
from .piece_conversion import PieceConversion
from .inventory import (
    Warehouse, ProductStock, StockLedger, StockPosting,
    StockPostingSkip, StockCount, StockCountItem,
)
from .audit import AuditLog
from .audit_query import OcrEventAudit
from .category_prompt import CategoryPrompt, classify_record
from .label_bg_color import LabelBgColorRule, extract_color_from_spec, extract_color_from_ocr
from .voice_mapping import VoiceMapping
from .daily_check import DailyOrderCheck

__all__ = [
    'get_db', 'DB_PATH', 'init_db',
    'WorkLog', 'ErrorLog', 'TodoItem', 'VehicleMaintenance', 'VehicleMaintenanceImage',
    'FireCheck', 'FireCheckImage',
    'UtilityPatrol', 'UtilityPatrolImage',
    'Notice', 'NoticeImage',
    'ShippingOrder', 'ShippingRecord', 'ShippingImage', 'PlacementImage',
    'InboundOrder', 'InboundRecord', 'InboundImage', 'InboundPlacementImage',
    'LoadingOrder', 'LoadingOrderRecord', 'LoadingOrderImage', 'LoadingPlacementImage',
    'UnifiedSearch', 'OcrMatchEvent',
    'PointCountSession', 'PointCountImage',
    'StockOutItem',
    'ProductUnit', 'ProductCategory', 'Product',
    'PieceConversion',
    'Warehouse', 'ProductStock', 'StockLedger', 'StockPosting',
    'StockPostingSkip', 'StockCount', 'StockCountItem',
    'AuditLog',
    'OcrEventAudit',
    'CategoryPrompt',
    'classify_record',
    'LabelBgColorRule',
    'extract_color_from_spec',
    'extract_color_from_ocr',
    'VoiceMapping',
    'DailyOrderCheck',
]


def __getattr__(name):
    """PEP 562 模块级 __getattr__ —— 让 `models.DB_PATH` 永远指向**当前**那个库。

    ⚠️ 为什么不能 `from ._db import DB_PATH`(按值再导出):
      那是在**导入 models 包那一刻**求值一次并固化下来。之后只要有人 reload 了
      `models._db`(典型:tests/conftest.py 切测试库、tests/test_stage16_fk_rebuild.py
      切临时库去验 FK 重建),`models.DB_PATH` 就变成**陈旧绑定** —— 指着旧库/已删文件,
      而生产代码走 `get_db()` 读的是 `models._db.DB_PATH`(新库)。
      两边对不上 → 测试把数据写进 A 库、应用读 B 库 →
      症状是「数据凭空消失 / 登录被闸门 302」,极难查。
      (2026-12-06 实测:`pytest tests/test_stage16_fk_rebuild.py tests/test_stock_product_retire.py`
       连环 10 条假红,根因就是这里。)

    现在 DB_PATH 走属性查找 → 每次都从 `models._db` 取当前值,切库后立即一致。
    """
    if name == 'DB_PATH':
        from . import _db
        return _db.DB_PATH
    raise AttributeError('module %r has no attribute %r' % (__name__, name))


def __dir__():
    return sorted(list(globals().keys()) + ['DB_PATH'])
