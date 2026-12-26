# -*- coding: utf-8 -*-
import json
import re
from datetime import timedelta

from odoo import fields, http  # type: ignore[reportMissingImports]
from odoo.http import request  # type: ignore[reportMissingImports]

from . import survey_portal_renderer as portal_renderer


class FnbSurveyController(http.Controller):
    """
    Cổng Web Đánh Giá Hài Lòng Khách Hàng F&B (/fnb/survey/<token>, /fnb/qr/branch/..., /fnb/qr/bill/...):
    - Giao diện Concept E3 ("Dining Boarding Pass / Thẻ Vé Xé Cuống", #1E5641, Zero-Emoji, Zero-CDN).
    - Hỗ trợ Dual-Mode POST: JSON AJAX (chạy animation xé cuống vé 640ms) và Fallback POST HTML truyền thống.
    - Chống Race-condition / Submit kép (Double-click / F5 - EC-05) & bảo mật ẩn 100% mã nội bộ (L19).
    """

    def _make_html_response(self, body, status=200):
        try:
            return request.make_response(
                body,
                headers=[('Content-Type', 'text/html; charset=utf-8')],
                status=status,
            )
        except RuntimeError:
            from werkzeug.wrappers import Response
            return Response(body, content_type='text/html; charset=utf-8', status=status)

    def _make_json_response(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False)
        try:
            return request.make_response(
                body,
                headers=[('Content-Type', 'application/json; charset=utf-8')],
                status=status,
            )
        except RuntimeError:
            from werkzeug.wrappers import Response
            return Response(body, content_type='application/json; charset=utf-8', status=status)

    def _wants_json(self):
        try:
            headers = request.httprequest.headers
            if headers.get('X-Requested-With') == 'XMLHttpRequest':
                return True
            accept = headers.get('Accept', '')
            return 'application/json' in accept and 'text/html' not in accept
        except (RuntimeError, AttributeError):
            return False

    def _render_friendly_404(self, token=''):
        body = portal_renderer.render_friendly_404_page()
        return self._make_html_response(body, status=404)

    def _render_thank_you_page(self, survey, already_submitted=False):
        body = portal_renderer.render_thanks_page(survey, already_submitted=already_submitted)
        return self._make_html_response(body, status=200)

    def _render_expired_qr_page(self, branch_name='', env=None, branch=None):
        body = portal_renderer.render_expired_qr_page(branch_name=branch_name, env=env, branch=branch)
        return self._make_html_response(body, status=200)

    def _render_already_submitted_bill_page(self, pos_order, survey=None):
        body = portal_renderer.render_bill_used_page(pos_order, survey=survey)
        return self._make_html_response(body, status=200)

    def _render_static_qr_already_submitted_page(self, branch_name='', table_no='', env=None, branch=None, last_dt=None):
        body = portal_renderer.render_cooldown_12h_page(
            branch_name=branch_name,
            table_no=table_no,
            env=env,
            branch=branch,
            last_dt=last_dt,
        )
        return self._make_html_response(body, status=200)

    def _render_survey_form(self, survey=None, branch=None, table_no='', submit_url='', error_msg=''):
        body = portal_renderer.render_form_page(
            survey=survey,
            branch=branch,
            table_no=table_no,
            submit_url=submit_url,
            error_msg=error_msg,
        )
        return self._make_html_response(body, status=200)

    @http.route([
        '/fnb/qr/branch/<string:branch_identifier>/<string:token>',
        '/fnb/qr/branch/<string:branch_identifier>/<string:token>/submit',
    ], type='http', auth='public', methods=['GET', 'POST'], csrf=False)
    def fnb_branch_static_qr_portal(self, branch_identifier, token, env=None, **kw):
        """
        Cổng Tiếp Nhận Quét Mã QR Tĩnh Tại Bàn Chi Nhánh:
        - Tách rời hoàn toàn GET khỏi Database: Quét / load trang không tạo bất kỳ bản ghi nháp rác nào.
        - Kiểm tra tính hợp lệ: Token hiện hành HOẶC Token cũ còn hạn chuyển tiếp.
        - Chống spam 12h: Kiểm tra cookie trình duyệt hoặc tần suất theo SĐT & Email.
        - Khi POST thành công: Tạo bản ghi khảo sát completed, kích hoạt cứu vãn nếu CSAT <= 2 / NPS <= 6.
        """
        if env is None:
            try:
                env = request.env
            except RuntimeError:
                pass
        Branch = env['fnb.branch'].sudo()
        domain = [
            '|',
            ('code', '=ilike', branch_identifier.strip()),
            ('id', '=', int(branch_identifier) if branch_identifier.strip().isdigit() else 0),
        ]
        branch = Branch.search(domain, limit=1)
        if not branch or not branch.active:
            return self._render_friendly_404(token)

        now_dt = fields.Datetime.now()
        is_current_token = bool(branch.qr_static_token and branch.qr_static_token == token)
        is_grace_token = bool(
            branch.qr_prev_token and branch.qr_prev_token == token
            and branch.qr_prev_token_expiry and now_dt <= branch.qr_prev_token_expiry
        )

        if not (is_current_token or is_grace_token):
            return self._render_expired_qr_page(branch.name, env=env, branch=branch)

        table_no = (kw.get('table') or kw.get('table_no') or kw.get('ban') or '').strip()
        cookie_key = f'fnb_sub_lock_{branch.id}'
        submit_url = f"/fnb/qr/branch/{branch_identifier}/{token}/submit"
        is_post = False
        try:
            if request.httprequest.method == 'POST':
                is_post = True
        except (RuntimeError, AttributeError):
            if kw.get('csat_score') or kw.get('nps_score'):
                is_post = True

        has_cookie = False
        try:
            if hasattr(request, 'httprequest') and request.httprequest.cookies:
                has_cookie = bool(request.httprequest.cookies.get(cookie_key))
        except (RuntimeError, AttributeError):
            pass

        # 1. XỬ LÝ GET REQUEST: Tuyệt đối KHÔNG ghi DB
        if not is_post:
            if has_cookie:
                return self._render_static_qr_already_submitted_page(
                    branch.name, table_no, env=env, branch=branch
                )
            return self._render_survey_form(branch=branch, table_no=table_no, submit_url=submit_url)

        # 2. XỬ LÝ POST REQUEST
        wants_json = self._wants_json()
        csat_val = kw.get('csat_score')
        nps_val = kw.get('nps_score')
        feedback = (kw.get('customer_feedback') or '').strip()
        cust_name = (kw.get('customer_name') or '').strip()
        cust_phone = (kw.get('customer_phone') or '').strip()
        cust_email = (kw.get('customer_email') or '').strip()
        table_no = (kw.get('table_no') or table_no).strip()

        def _cooldown_response(last_dt=None):
            if wants_json:
                return self._make_json_response({
                    'status': 'cooldown-12h',
                    'card_html': portal_renderer.render_cooldown_12h_card(
                        branch_name=branch.name,
                        table_no=table_no,
                        env=env,
                        branch=branch,
                        last_dt=last_dt,
                    ),
                })
            return self._render_static_qr_already_submitted_page(
                branch.name, table_no, env=env, branch=branch, last_dt=last_dt
            )

        if has_cookie:
            return _cooldown_response()

        # Chặn nếu số điện thoại này đã submit hoàn tất trong 12h
        if cust_phone:
            clean_digits = re.sub(r'\D', '', cust_phone)
            if len(clean_digits) >= 9:
                twelve_hours_ago = fields.Datetime.now() - timedelta(hours=12)
                recent_survey = env['crm.fnb.survey.response'].sudo().search([
                    ('branch_id', '=', branch.id),
                    ('source', '=', 'qr_static'),
                    ('phone', 'like', clean_digits[-9:]),
                    ('create_date', '>=', twelve_hours_ago),
                    ('state', '=', 'completed'),
                ], limit=1)
                if recent_survey:
                    return _cooldown_response(last_dt=recent_survey.completed_date or recent_survey.create_date)

        # Chặn nếu email này đã submit hoàn tất trong 12h tại chi nhánh (Anti-spam L11)
        if cust_email:
            clean_email = cust_email.strip().lower()
            if clean_email and '@' in clean_email:
                twelve_hours_ago = fields.Datetime.now() - timedelta(hours=12)
                recent_email_survey = env['crm.fnb.survey.response'].sudo().search([
                    ('branch_id', '=', branch.id),
                    ('source', '=', 'qr_static'),
                    ('email', '=ilike', clean_email),
                    ('create_date', '>=', twelve_hours_ago),
                    ('state', '=', 'completed'),
                ], limit=1)
                if recent_email_survey:
                    return _cooldown_response(last_dt=recent_email_survey.completed_date or recent_email_survey.create_date)

        # Kiểm tra tính hợp lệ của điểm CSAT và NPS
        try:
            csat_int = int(csat_val)
            nps_int = int(nps_val)
            if csat_int not in (1, 2, 3, 4, 5) or not (0 <= nps_int <= 10):
                raise ValueError()
        except (TypeError, ValueError):
            err_msg = "Vui lòng chọn đầy đủ mức độ hài lòng (1-5 sao) và giới thiệu (0-10 điểm)!"
            if wants_json:
                return self._make_json_response({'status': 'error', 'error': err_msg})
            return self._render_survey_form(
                branch=branch, table_no=table_no, submit_url=submit_url, error_msg=err_msg
            )

        # Thu phễu khách hàng
        Survey = env['crm.fnb.survey.response'].sudo()
        ICP = env['ir.config_parameter'].sudo()
        auto_create_param = ICP.get_param('crm_fnb.auto_create_customer_from_survey', 'True')
        auto_create_enabled = auto_create_param in ('True', '1', True)
        partner = False

        if cust_phone or cust_email:
            survey_helper = Survey.new({'branch_id': branch.id, 'source': 'qr_static'})
            if auto_create_enabled:
                partner = survey_helper._find_or_create_fnb_partner(
                    name=cust_name or 'Khách quét QR Bàn',
                    phone=cust_phone,
                    email=cust_email,
                    branch=branch,
                    source='qr_static',
                )
            else:
                clean_phone = survey_helper._sanitize_vietnamese_phone(cust_phone)
                clean_email = survey_helper._sanitize_email(cust_email)
                if clean_phone:
                    for p in env['res.partner'].sudo().search([('phone', '!=', False)]):
                        p_clean = re.sub(r'[\s\-\.\+]+', '', p.phone or '')
                        if p_clean.startswith('84'):
                            p_clean = '0' + p_clean[2:]
                        if p_clean == clean_phone:
                            partner = p
                            break
                if not partner and clean_email:
                    partner = env['res.partner'].sudo().search([('email', '=ilike', clean_email)], limit=1)

        tpl = env['crm.fnb.survey.template'].sudo().get_contextual_template('survey', source='qr_static')
        survey_vals = {
            'branch_id': branch.id,
            'source': 'qr_static',
            'template_id': tpl.id if tpl else False,
            'partner_id': partner.id if partner else False,
            'partner_name': cust_name or (partner.name if partner else False),
            'phone': cust_phone or (partner.phone if partner else False),
            'email': cust_email or (partner.email if partner else False),
            'state': 'draft',
        }
        if hasattr(Survey, 'table_no') and table_no:
            survey_vals['table_no'] = table_no

        survey = Survey.create(survey_vals)
        survey.action_submit_from_portal(csat_int, nps_int, feedback)

        if wants_json:
            response = self._make_json_response({
                'status': 'thanks',
                'card_html': portal_renderer.render_thanks_card(survey, already_submitted=False),
            })
        else:
            response = self._render_thank_you_page(survey, already_submitted=False)

        try:
            response.set_cookie(cookie_key, '1', max_age=12 * 3600)
        except Exception:
            pass
        return response

    @http.route([
        '/fnb/qr/bill/<string:bill_token>',
    ], type='http', auth='public', methods=['GET'], csrf=False)
    def fnb_bill_dynamic_qr_portal(self, bill_token, env=None, **kw):
        """
        Cổng Tiếp Nhận Quét Mã QR Động Dưới Chân Bill POS (Gói 5 Phase 2):
        - Tra cứu Đơn hàng POS theo fnb_qr_token (fallback access_token, uuid, pos_reference).
        - Kiểm tra Chính sách 1 Bill - 1 Lượt Đánh Giá (fnb_feedback_submitted).
        - Khởi tạo/tìm phiếu khảo sát draft gắn pos_order_id, branch_id, source='qr_dynamic' và mở form.
        """
        if env is None:
            try:
                env = request.env
            except RuntimeError:
                pass
        PosOrder = env['pos.order'].sudo()
        clean_token = bill_token.strip()
        domain = [
            '|', '|', '|',
            ('fnb_qr_token', '=', clean_token),
            ('access_token', '=', clean_token),
            ('uuid', '=', clean_token),
            ('pos_reference', '=', clean_token),
        ]
        pos_order = PosOrder.search(domain, limit=1)
        if not pos_order:
            return self._render_friendly_404(bill_token)

        # Chặn tuyệt đối: Không áp dụng khảo sát đánh giá cho đơn hoàn tiền / hóa đơn giá trị âm
        if pos_order.amount_total <= 0 or getattr(pos_order, 'is_refund', False) or getattr(pos_order, 'refunded_order_id', False):
            return self._render_friendly_404(bill_token)

        if not pos_order.fnb_qr_token:
            pos_order.write({'fnb_qr_token': clean_token})

        if pos_order.fnb_feedback_submitted:
            return self._render_already_submitted_bill_page(pos_order, pos_order.fnb_survey_id)

        Survey = env['crm.fnb.survey.response'].sudo()
        survey = Survey.search([
            ('pos_order_id', '=', pos_order.id),
            ('state', '=', 'draft'),
        ], limit=1)

        if not survey:
            partner = pos_order.partner_id
            tpl = env['crm.fnb.survey.template'].sudo().get_contextual_template('survey', source='qr_dynamic')
            survey = Survey.create({
                'pos_order_id': pos_order.id,
                'branch_id': pos_order.fnb_branch_id.id if pos_order.fnb_branch_id else False,
                'template_id': tpl.id if tpl else False,
                'partner_id': partner.id if partner else False,
                'partner_name': partner.name if partner else False,
                'phone': partner.phone if partner else False,
                'email': partner.email if partner else False,
                'source': 'qr_dynamic',
                'state': 'draft',
            })

        return self._render_survey_form(survey)

    @http.route([
        '/fnb/survey/<string:token>',
        '/fnb/survey/<string:token>/submit',
    ], type='http', auth='public', methods=['GET', 'POST'], csrf=False)
    def fnb_Customer_survey_portal(self, token, **post):
        Survey = request.env['crm.fnb.survey.response'].sudo()
        survey = Survey.search([('token', '=', token)], limit=1)
        if not survey or survey.state == 'expired':
            return self._render_friendly_404(token)

        if request.httprequest.method == 'POST':
            wants_json = self._wants_json()

            if survey.state == 'completed':
                if wants_json:
                    return self._make_json_response({
                        'status': 'thanks',
                        'card_html': portal_renderer.render_thanks_card(survey, already_submitted=True),
                    })
                return self._render_thank_you_page(survey, already_submitted=True)

            if survey.pos_order_id and survey.pos_order_id.fnb_feedback_submitted:
                pos_order = survey.pos_order_id
                if wants_json:
                    return self._make_json_response({
                        'status': 'bill-used',
                        'card_html': portal_renderer.render_bill_used_card(pos_order, pos_order.fnb_survey_id or survey),
                    })
                return self._render_already_submitted_bill_page(pos_order, pos_order.fnb_survey_id or survey)

            csat_val = post.get('csat_score')
            nps_val = post.get('nps_score')
            feedback = post.get('customer_feedback', '')
            cust_name = (post.get('customer_name') or '').strip()
            cust_phone = (post.get('customer_phone') or '').strip()
            cust_email = (post.get('customer_email') or '').strip()

            survey_vals = {}
            if cust_name:
                survey_vals['partner_name'] = cust_name
            if cust_phone:
                survey_vals['phone'] = cust_phone
            if cust_email:
                survey_vals['email'] = cust_email

            ICP = request.env['ir.config_parameter'].sudo()
            auto_create_param = ICP.get_param('crm_fnb.auto_create_customer_from_survey', 'True')
            auto_create_enabled = auto_create_param in ('True', '1', True)

            if (cust_phone or cust_email) and not survey.partner_id:
                if auto_create_enabled:
                    partner = survey._find_or_create_fnb_partner(
                        name=cust_name or survey.partner_name,
                        phone=cust_phone or survey.phone,
                        email=cust_email or survey.email,
                        branch=survey.branch_id,
                        source=survey.source,
                    )
                    if partner:
                        survey_vals['partner_id'] = partner.id
                else:
                    clean_phone = survey._sanitize_vietnamese_phone(cust_phone)
                    clean_email = survey._sanitize_email(cust_email)
                    matched = False
                    if clean_phone:
                        for p in request.env['res.partner'].sudo().search([('phone', '!=', False)]):
                            p_clean = re.sub(r'[\s\-\.\+]+', '', p.phone or '')
                            if p_clean.startswith('84'):
                                p_clean = '0' + p_clean[2:]
                            if p_clean == clean_phone:
                                matched = p
                                break
                    if not matched and clean_email:
                        matched = request.env['res.partner'].sudo().search([('email', '=ilike', clean_email)], limit=1)
                    if matched:
                        survey_vals['partner_id'] = matched.id

            if survey_vals:
                survey.sudo().write(survey_vals)

            try:
                was_first_submit = survey.action_submit_from_portal(csat_val, nps_val, feedback)
                if wants_json:
                    return self._make_json_response({
                        'status': 'thanks',
                        'card_html': portal_renderer.render_thanks_card(
                            survey, already_submitted=not was_first_submit
                        ),
                    })
                return self._render_thank_you_page(survey, already_submitted=not was_first_submit)
            except Exception as e:
                if wants_json:
                    return self._make_json_response({'status': 'error', 'error': str(e)})
                return self._render_survey_form(survey, error_msg=str(e))

        if survey.state == 'completed':
            return self._render_thank_you_page(survey, already_submitted=True)

        return self._render_survey_form(survey)
