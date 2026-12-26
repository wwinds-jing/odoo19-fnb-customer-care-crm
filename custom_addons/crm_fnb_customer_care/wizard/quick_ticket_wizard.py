# -*- coding: utf-8 -*-
from odoo import models, fields, api, _


class QuickTicketWizard(models.TransientModel):
    _name = 'crm.fnb.ticket.quick.wizard'
    _description = 'Tạo Ticket Nhanh tại Quầy POS'

    name = fields.Char(
        string='Sự cố / Yêu cầu',
        required=True
    )
    partner_id = fields.Many2one(
        'res.partner',
        string='Khách hàng',
        help='Chọn khách hàng nếu có thông tin (không bắt buộc).'
    )
    ticket_type_id = fields.Many2one(
        'crm.fnb.ticket.type',
        string='Loại Sự Cố',
        required=True,
        help='Phân loại sự cố để hệ thống tự động tính SLA xử lý.'
    )
    branch_id = fields.Many2one(
        'fnb.branch',
        string='Chi nhánh',
        required=True,
        default=lambda self: self._default_branch_id(),
        help='Chi nhánh phát sinh sự việc.'
    )
    priority = fields.Selection([
        ('0', 'Thấp'),
        ('1', 'Bình thường'),
        ('2', 'Cao'),
        ('3', 'Khẩn cấp')
    ], string='Độ Khẩn Cấp', default='1')
    description = fields.Text(
        string='Ghi chú nhanh'
    )

    @api.model
    def _default_branch_id(self):
        user = self.env.user
        # 1. Tìm từ POS session đang mở của user
        pos_session = self.env['pos.session'].search([
            ('user_id', '=', user.id),
            ('state', '!=', 'closed')
        ], limit=1)
        if pos_session and pos_session.config_id.fnb_branch_id:
            return pos_session.config_id.fnb_branch_id.id

        # 2. Tìm chi nhánh mà user được phân làm Quản lý (BM)
        branch = self.env['fnb.branch'].search([('manager_ids', 'in', user.id)], limit=1)
        if branch:
            return branch.id

        # 3. Lấy chi nhánh đầu tiên trong hệ thống
        first_branch = self.env['fnb.branch'].search([], limit=1)
        return first_branch.id if first_branch else False

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        if self.partner_id and self.partner_id.fnb_customer_segment:
            if self.partner_id.fnb_customer_segment.is_top_tier():
                self.priority = '3'

    def action_create_ticket(self):
        self.ensure_one()
        # Gọi create trên crm.fnb.ticket, backend sẽ tự động điền CSKH (Round-Robin), BM, SLA...
        ticket_vals = {
            'name': self.name,
            'partner_id': self.partner_id.id if self.partner_id else False,
            'ticket_type_id': self.ticket_type_id.id,
            'branch_id': self.branch_id.id,
            'priority': self.priority,
            'description': f"<p>{self.description}</p>" if self.description else False,
            'source': 'pos',
        }
        ticket = self.env['crm.fnb.ticket'].create(ticket_vals)

        cskh_name = ticket.cskh_id.name if ticket.cskh_id else 'Tổng đài'
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Tạo Ticket Thành Công!'),
                'message': _('Ticket "%s" đã được tạo và tự động chuyển tới CSKH (%s).') % (ticket.name, cskh_name),
                'sticky': False,
                'type': 'success',
                'next': {'type': 'ir.actions.act_window_close'}
            }
        }
