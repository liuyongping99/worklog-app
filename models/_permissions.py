from enum import Enum


class Action(str, Enum):
    CREATE_TASK = "create_task"
    EDIT_TASK = "edit_task"
    ASSIGN = "assign"
    CODING_CLAIM = "coding_claim"
    CODING_DONE = "coding_done"
    CODING_RELEASE = "coding_release"
    LOAD = "load"          # 装货(含出发)
    ARRIVE = "arrive"
    UNLOAD = "unload"
    COUNT = "count"
    DRIVER_RELEASE = "driver_release"
    TASK_CANCEL = "task_cancel"
    RETURN_CREATE = "return_create"
    # ── 2026-12-16 A 档新增(此前这些操作**没有任何角色校验**)──
    SIGN_OFF = "sign_off"                  # 签收完成(已卸货 → 已完成)
    EDIT_ORDER = "edit_order"              # 改明细 / 改订单头 / 删订单
    DELETE_IMAGE = "delete_image"          # 删行级图(= 删证据)
    MANUAL_VERIFY = "manual_verify"        # 人工核查(覆盖 AI 判定 → 绿牌)
    EXPORT_AUDIT = "export_audit"          # 导出审计事件(含 AI 提示词与原始返回)
    VIEW_COST_PRICE = "view_cost_price"    # 商品主数据(含成本价)
    STOCK_POST = "stock_post"              # 库存过账/红冲/归零/启停/提交盘点
    # ── 2026-12-16 A 档补漏(独立复核发现)──
    CAPTURE = "capture"                    # 现场采集(拍照/摆放图/打点/拷贝纸):只加证据,不改单据
    MANAGE_STAFF = "manage_staff"          # 人员档案增删改(权限源头,防低权限铸高权限账号)


def _get_role(operator):
    """兼容 dataclass Staff 实例和 dict 两种 operator 形式。"""
    if operator is None:
        return None
    if isinstance(operator, dict):
        return operator.get("role")
    return getattr(operator, "role", None)


def _get_id(operator):
    """兼容 dataclass Staff 实例和 dict 两种 operator 形式。"""
    if operator is None:
        return None
    if isinstance(operator, dict):
        return operator.get("id")
    return getattr(operator, "id", None)


def _get_driver_id(task):
    if task is None:
        return None
    if isinstance(task, dict):
        return task.get("driver_id")
    return getattr(task, "driver_id", None)


def _get_status(task):
    if task is None:
        return None
    if isinstance(task, dict):
        return task.get("status")
    return getattr(task, "status", None)


def can(operator, action: Action, task=None) -> bool:
    """集中权限判断。operator 是 Staff 实例(或 dict 含 role/id), task 是 Task 实例。"""
    role = _get_role(operator)
    op_id = _get_id(operator)
    if role is None:
        return False

    # 任意登录者(司机/调度/文员/搬运/打码/仓管) 可建单/编辑
    if action in (Action.CREATE_TASK, Action.EDIT_TASK):
        return role in ("司机", "调度", "文员", "搬运", "打码", "仓管")

    # 打码三操作
    if action in (Action.CODING_CLAIM, Action.CODING_DONE, Action.CODING_RELEASE):
        return role == "打码"

    # ── 2026-12-16 A 档:订单/审核/导出/库存 的角色门 ──
    # 背景(实机复现):此前 can() **只在 blueprints/task_flow.py 被调用**,
    #   三单写端点、库存改账端点、审计导出、商品主数据**一处都没接** →
    #   最低权限的「打码」员工实测能改/删他人订单与行级图、能导出 20MB 审计 CSV。
    #
    # 角色口径(按生产库实际分布: 文员 44 / 调度 6 / 仓管 2 / 司机 1 / 打码 1):
    #   · 文员是主力 → 订单写操作、核查、过账都放行
    #   · 调度 → 订单写操作、核查、导出、放行
    #   · 仓管 → 订单写操作、核查、库存过账、看成本价
    #   · 司机 → 只推进自己的任务(见下方), 不改订单(避免误改他人单据)
    #   · 打码 → 只打码, 不碰订单与核查
    if action in (Action.EDIT_ORDER, Action.DELETE_IMAGE, Action.MANUAL_VERIFY):
        return role in ("文员", "调度", "仓管")
    if action == Action.EXPORT_AUDIT:
        # 审计导出实测 20MB, 含完整 AI 提示词 + 大模型原始返回 + 核查人姓名
        return role in ("文员", "调度")
    if action == Action.VIEW_COST_PRICE:
        return role in ("文员", "调度", "仓管")
    if action == Action.STOCK_POST:
        return role in ("文员", "调度", "仓管")
    if action == Action.CAPTURE:
        # 现场采集:谁在现场谁拍照 —— 文员/调度/仓管/司机/搬运都可,打码不行。
        # 口径依据:拍照/摆位/打点只**加证据**,不改单据数字,不属于「改单据」。
        return role in ("文员", "调度", "仓管", "司机", "搬运")
    if action == Action.MANAGE_STAFF:
        # 人员档案 = 权限的源头。独立复核发现:低权限账号(如「打码」)能
        #   POST /staff/add 建出 role=调度 的账号 → 再登录就拿到高权限
        #   (改订单 / 导出审计 / 库存改账)→ 提权链。
        # → 名册只给管理岗维护。
        return role in ("调度", "文员", "仓管")
    if action == Action.SIGN_OFF:
        # 签收完成: 本单司机, 或文员/仓管代录签收单
        if role == "司机":
            if task is None:
                return False
            return _get_driver_id(task) == op_id
        return role in ("文员", "仓管")

    # 指派司机
    if action == Action.ASSIGN:
        return role in ("调度", "文员")

    # 点数
    if action == Action.COUNT:
        return role in ("文员", "仓管")

    # 装/到/卸
    if action in (Action.LOAD, Action.ARRIVE, Action.UNLOAD, Action.RETURN_CREATE):
        if role != "司机":
            return False
        if task is None:
            return False
        return _get_driver_id(task) == op_id

    # 司机退单
    if action == Action.DRIVER_RELEASE:
        if role != "司机" or task is None:
            return False
        return _get_driver_id(task) == op_id and _get_status(task) in ("准备中", "已装货")

    # 任务作废
    if action == Action.TASK_CANCEL:
        if role not in ("调度", "文员") or task is None:
            return False
        return _get_status(task) == "准备中"

    return False


__all__ = ["Action", "can"]