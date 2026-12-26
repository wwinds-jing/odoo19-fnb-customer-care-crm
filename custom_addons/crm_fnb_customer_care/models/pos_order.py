# -*- coding: utf-8 -*-
import secrets
from markupsafe import Markup
from odoo import api, fields, models, _


class PosOrder(models.Model):
    _inherit = 'pos.order'

    fnb_qr_token = fields.Char(
        string='Token QR Động', copy=False, index=True, readonly=True,
        help='Mã token URL-safe 24 ký tự riêng biệt của hóa đơn này để khách quét mã khảo sát.'
    )
    fnb_qr_url = fields.Char(
        string='Đường dẫn Khảo Sát Bill', compute='_compute_fnb_qr_url', store=False,
        help='URL đầy đủ để tạo mã QR động in dưới chân hóa đơn.'
    )
    fnb_feedback_submitted = fields.Boolean(
        string='Đã Gửi Đánh Giá', default=False, copy=False, tracking=True,
        help='Đánh dấu hóa đơn này đã được khách hàng gửi đánh giá (chống gửi lặp).'
    )
    fnb_survey_id = fields.Many2one(
        'crm.fnb.survey.response', string='Phiếu Khảo Sát F&B', copy=False, readonly=True,
        help='Bản ghi khảo sát thu thập từ mã QR của hóa đơn này.'
    )
    fnb_ticket_id = fields.Many2one(
        'crm.fnb.ticket', string='Vé Sự Cố F&B', copy=False, readonly=True,
        help='Vé sự cố cứu vãn tự động sinh ra nếu khách đánh giá 1-2 sao.'
    )
    fnb_branch_id = fields.Many2one(
        'fnb.branch', string='Chi Nhánh F&B', compute='_compute_fnb_branch_id', store=True, index=True,
        help='Chi nhánh F&B quản lý điểm bán phát sinh đơn hàng này.'
    )

    @api.model
    def _generate_fnb_qr_token(self):
        """Sinh chuỗi Token ngẫu nhiên URL-safe 24 ký tự."""
        return secrets.token_urlsafe(18)

    @api.depends('fnb_qr_token')
    def _compute_fnb_qr_url(self):
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url', 'http://localhost:8069').rstrip('/')
        for rec in self:
            token = rec.fnb_qr_token or ''
            rec.fnb_qr_url = f"{base_url}/fnb/qr/bill/{token}" if token else ''

    @api.depends('session_id.config_id.fnb_branch_id', 'config_id.fnb_branch_id')
    def _compute_fnb_branch_id(self):
        for rec in self:
            branch = False
            if rec.session_id and rec.session_id.config_id and rec.session_id.config_id.fnb_branch_id:
                branch = rec.session_id.config_id.fnb_branch_id
            elif rec.config_id and rec.config_id.fnb_branch_id:
                branch = rec.config_id.fnb_branch_id
            rec.fnb_branch_id = branch

    @api.model_create_multi
    def create(self, vals_list):
        partner_ids = [vals.get('partner_id') for vals in vals_list if vals.get('partner_id')]
        silent_partner_ids = set(
            self.env['res.partner'].sudo().browse(partner_ids).filtered('fnb_vip_silent_care').ids
        ) if partner_ids else set()

        for vals in vals_list:
            is_refund = (
                vals.get('amount_total', 0) <= 0
                or vals.get('is_refund')
                or vals.get('refunded_order_id')
                or vals.get('refunded_order_ids')
            )
            if is_refund:
                # Tuyệt đối không sinh token QR khảo sát cho đơn hoàn tiền / đơn giá trị âm
                vals['fnb_qr_token'] = False
            elif not vals.get('fnb_qr_token'):
                vals['fnb_qr_token'] = self._generate_fnb_qr_token()
        orders = super().create(vals_list)
        orders._complete_vip_silent_care_for_orders(candidate_partner_ids=silent_partner_ids)
        orders._refresh_bod_revenue_kpis()
        return orders

    def write(self, vals):
        silent_partner_ids = set()
        if any(k in vals for k in ('state', 'partner_id', 'amount_total')):
            check_partners = self.mapped('partner_id').sudo().filtered('fnb_vip_silent_care')
            silent_partner_ids = set(check_partners.ids)
            if vals.get('partner_id'):
                new_partner = self.env['res.partner'].sudo().browse(vals['partner_id'])
                if new_partner.exists() and new_partner.fnb_vip_silent_care:
                    silent_partner_ids.add(new_partner.id)
        res = super().write(vals)
        if silent_partner_ids:
            self._complete_vip_silent_care_for_orders(candidate_partner_ids=silent_partner_ids)
        if any(k in vals for k in ('state', 'amount_total', 'fnb_branch_id', 'date_order')):
            self._refresh_bod_revenue_kpis()
        return res

    def _refresh_bod_revenue_kpis(self):
        """Làm tươi real-time các chỉ tiêu KPI net_revenue/aov đang mở khi phát sinh đơn thanh toán hoặc hoàn tiền."""
        paid_orders = self.filtered(lambda o: o.state in ('paid', 'done', 'invoiced'))
        if not paid_orders:
            return
        branch_ids = paid_orders.mapped('fnb_branch_id').ids
        order_dates = [fields.Date.to_date(d) for d in paid_orders.mapped('date_order') if d]
        if branch_ids or order_dates:
            self.env['crm.fnb.kpi.target'].sudo().refresh_kpi_for_event(
                metrics=['net_revenue', 'aov'],
                branch_ids=branch_ids or None,
                dates=order_dates or None,
            )

    def _complete_vip_silent_care_for_orders(self, candidate_partner_ids=None):
        """Phương án 1: Khi phát sinh đơn POS mua hàng hợp lệ (không hoàn tiền) của khách đang bật
        cờ VIP Silent Care, tự động hạ cờ và ghi Log Chatter đối chứng tại hồ sơ khách hàng.
        """
        handled_partner_ids = set()
        for order in self:
            partner = order.partner_id
            if not partner or partner.id in handled_partner_ids:
                continue
            is_paid = order.state in ('paid', 'done', 'invoiced')
            is_refund = (
                order.amount_total <= 0
                or getattr(order, 'is_refund', False)
                or bool(getattr(order, 'refunded_order_id', False))
            )
            if not is_paid or is_refund:
                continue

            should_complete = partner.fnb_vip_silent_care or (
                candidate_partner_ids is not None and partner.id in candidate_partner_ids
            )
            if not should_complete:
                continue

            order_date = fields.Date.to_date(order.date_order or fields.Datetime.now())
            if partner.fnb_vip_silent_care_date and order_date < partner.fnb_vip_silent_care_date:
                continue

            handled_partner_ids.add(partner.id)
            partner_sudo = partner.sudo()
            if partner_sudo.fnb_vip_silent_care:
                partner_sudo.write({'fnb_vip_silent_care': False})

            branch_or_pos_name = (
                order.fnb_branch_id.name
                or order.config_id.name
                or order.session_id.config_id.name
                or _('Điểm bán POS')
            )
            bill_ref = order.pos_reference or order.name or f"POS-{order.id}"
            partner_sudo.message_post(
                body=Markup(_(
                    "⭐ <b>HOÀN TẤT CHĂM SÓC NGẦM TẠI POS:</b> "
                    "Khách hàng đã dùng bữa tại <b>%s</b> (Hóa đơn <b>%s</b>). "
                    "Đã nhắc lưu ý phục vụ trên POS và hoàn tất chu trình."
                )) % (branch_or_pos_name, bill_ref),
                subtype_xmlid='mail.mt_note',
            )

    def action_view_fnb_survey(self):
        """Mở chi tiết phiếu khảo sát gắn với hóa đơn này."""
        self.ensure_one()
        if not self.fnb_survey_id:
            return {'type': 'ir.actions.act_window_close'}
        return {
            'name': _('Phiếu Khảo Sát: %s') % self.fnb_survey_id.code,
            'type': 'ir.actions.act_window',
            'res_model': 'crm.fnb.survey.response',
            'res_id': self.fnb_survey_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_view_fnb_ticket(self):
        """Mở chi tiết vé sự cố gắn với hóa đơn này."""
        self.ensure_one()
        if not self.fnb_ticket_id:
            return {'type': 'ir.actions.act_window_close'}
        return {
            'name': _('Vé Sự Cố: %s') % (self.fnb_ticket_id.code or self.fnb_ticket_id.name),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.fnb.ticket',
            'res_id': self.fnb_ticket_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_send_receipt(self, email, ticket_image, basic_image):
        """Chuẩn hóa email gửi hóa đơn từ POS: loại bỏ khoảng trắng và làm giàu email vào hồ sơ khách hàng."""
        email_clean = (email or '').strip()
        res = super().action_send_receipt(email_clean, ticket_image, basic_image)
        for order in self:
            if order.partner_id and not order.partner_id.email and email_clean:
                order.partner_id.sudo().write({'email': email_clean})
        return res

