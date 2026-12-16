# -*- coding: utf-8 -*-
"""A 档(2026-12-16)角色门统一出口。

背景(2026-12-16 实机复现):
    `models/_permissions.can()` 此前**只在 blueprints/task_flow.py 被调用**——
    三单写端点、库存改账端点、审计导出、商品主数据**一处都没接**。
    后果:最低权限的「打码」员工实测能改/删他人订单与行级图、能导出 20MB 审计 CSV、
    能提交盘点改动账面数。任务流那 7 个动作有门,订单/库存/审计几十个写口**裸奔**。

现在:这些出口统一走本模块 → 口径只有一份(`models/_permissions.can`),
     角色表也只维护一处(`models/_permissions` 的规则段)。

用法:
    from blueprints._perm import Action, current_operator, has

    if not has(Action.EDIT_ORDER):
        return jsonify({'success': False, 'error': '无权限修改订单'}), 403

⚠️ 权限检查要插在端点**最前面** —— 未授权时不该泄露「这条记录存不存在」
   (404 与 403 的差别本身就是信息)。
"""
from flask import session

from models._permissions import Action, can
from models.tasks_flow import StaffDB

__all__ = ['Action', 'can', 'current_operator', 'has', 'deny_msg']


def current_operator():
    """当前操作员(StaffDB dict)或 None。

    ⚠️ 拿不到就返回 None —— `can(None, ...)` 恒为 False(见 models/_permissions.can),
       即「查不到人」一律按无权处理,绝不 fail-open。
    """
    op_id = session.get('operator_id')
    if op_id is None:
        return None
    try:
        op = StaffDB.get_by_id(int(op_id))
    except Exception:
        return None
    return op or None


def has(action, task=None):
    """当前操作员是否有该动作的权限。"""
    return bool(can(current_operator(), action, task))


def deny_msg(action):
    """统一的拒绝文案(按动作给一句人话,便于前端直接显示)。"""
    return {
        Action.EDIT_ORDER: '无权限修改订单',
        Action.DELETE_IMAGE: '无权限删除图片',
        Action.MANUAL_VERIFY: '无权限执行人工核查',
        Action.EXPORT_AUDIT: '无权限导出审计事件',
        Action.VIEW_COST_PRICE: '无权限查看/维护商品成本价',
        Action.STOCK_POST: '无权限执行库存改账',
        Action.CAPTURE: '无权限执行现场采集(拍照/点数)',
        Action.MANAGE_STAFF: '无权限维护人员档案',
    }.get(action, '无权限执行该操作')
