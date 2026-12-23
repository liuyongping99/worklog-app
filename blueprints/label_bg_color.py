# -*- coding: utf-8 -*-
"""缺色标签 · 背景色→审核确认颜色映射维护页蓝图（2026-12-23）。

  GET    /manage/label-bg-color-rules                        维护主页
  GET    /api/v1/manage/label-bg-color-rules/list            列表查询
  POST   /api/v1/manage/label-bg-color-rules                 新增/更新（按唯一键 upsert）
  PATCH  /api/v1/manage/label-bg-color-rules/<int:rule_id>   编辑
  POST   /api/v1/manage/label-bg-color-rules/<int:rule_id>/status  启用/停用
  DELETE /api/v1/manage/label-bg-color-rules/<int:rule_id>   删除

写操作自动受 app.py::_require_operator_for_api_mutations 身份闸门保护。
"""
from flask import Blueprint, current_app, jsonify, render_template, request

from models.label_bg_color import (
    BG_COLOR_CN, VALID_BG_COLORS, LabelBgColorRule, extract_color_from_spec,
)

bp = Blueprint('manage_label_bg_color', __name__)

APPROVED_COLORS = (
    '黑色', '白色', '红色', '蓝色', '绿色', '黄色',
    '灰色', '紫色', '棕色', '米色', '米白', '杏色', '粉色', '橙色',
)


@bp.route('/manage/label-bg-color-rules')
def manage_page():
    return render_template(
        'manage-label-bg-color.html',
        bg_colors=BG_COLOR_CN,
        approved_colors=APPROVED_COLORS,
    )


@bp.route('/api/v1/manage/label-bg-color-rules/list', methods=['GET'])
def api_list():
    keyword = (request.args.get('keyword') or '').strip()
    include_archived = request.args.get('include_archived') == '1'
    try:
        rows = LabelBgColorRule.list_rules(
            keyword=keyword or None, include_archived=include_archived)
        return jsonify({'success': True, 'rows': rows, 'count': len(rows)})
    except Exception:
        current_app.logger.exception('label bg color list failed')
        return jsonify({'success': False, 'error': '查询失败'}), 500


@bp.route('/api/v1/manage/label-bg-color-rules', methods=['POST'])
def api_upsert():
    data = request.get_json(silent=True) or {}
    try:
        row = LabelBgColorRule.upsert(
            data.get('product_name_keyword'),
            data.get('bg_color'),
            data.get('approved_color'),
            source='manual',
        )
        return jsonify({'success': True, 'row': row})
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    except Exception:
        current_app.logger.exception('label bg color upsert failed')
        return jsonify({'success': False, 'error': '保存失败'}), 500


@bp.route('/api/v1/manage/label-bg-color-rules/<int:rule_id>', methods=['PATCH'])
def api_update(rule_id):
    data = request.get_json(silent=True) or {}
    if not LabelBgColorRule.get_by_id(rule_id):
        return jsonify({'success': False, 'error': f'规则 #{rule_id} 不存在'}), 404
    try:
        row = LabelBgColorRule.update(
            rule_id,
            product_name_keyword=data.get('product_name_keyword'),
            bg_color=data.get('bg_color'),
            approved_color=data.get('approved_color'),
        )
        return jsonify({'success': True, 'row': row})
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)}), 400
    except Exception:
        current_app.logger.exception('label bg color update failed')
        return jsonify({'success': False, 'error': '更新失败'}), 500


@bp.route('/api/v1/manage/label-bg-color-rules/<int:rule_id>/status', methods=['POST'])
def api_status(rule_id):
    data = request.get_json(silent=True) or {}
    status = data.get('status')
    if status not in ('active', 'archived'):
        return jsonify({'success': False, 'error': 'status 必须是 active 或 archived'}), 400
    if not LabelBgColorRule.get_by_id(rule_id):
        return jsonify({'success': False, 'error': f'规则 #{rule_id} 不存在'}), 404
    try:
        LabelBgColorRule.set_status(rule_id, status)
        return jsonify({'success': True, 'id': rule_id, 'status': status})
    except Exception:
        current_app.logger.exception('label bg color status failed')
        return jsonify({'success': False, 'error': '更新状态失败'}), 500


@bp.route('/api/v1/manage/label-bg-color-rules/<int:rule_id>', methods=['DELETE'])
def api_delete(rule_id):
    try:
        if not LabelBgColorRule.delete(rule_id):
            return jsonify({'success': False, 'error': f'规则 #{rule_id} 不存在'}), 404
        return jsonify({'success': True, 'id': rule_id})
    except Exception:
        current_app.logger.exception('label bg color delete failed')
        return jsonify({'success': False, 'error': '删除失败'}), 500


@bp.route('/api/v1/manage/label-bg-color-rules/suggest-color', methods=['GET'])
def api_suggest_color():
    """按规格预览自动抽取的颜色，便于人工维护时对照。"""
    spec = request.args.get('specification', '')
    return jsonify({'success': True, 'color': extract_color_from_spec(spec)})
