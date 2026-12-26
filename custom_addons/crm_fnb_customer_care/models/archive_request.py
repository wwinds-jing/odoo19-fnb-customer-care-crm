# pyright: reportMissingImports=false
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class CRMFNBArchiveRequest(models.Model):
    _name = 'crm.fnb.archive.request'
    _description = 'Archive Approval Request'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _rec_names_search = ['name', 'ticket_code', 'ticket_name']

    name = fields.Char(string='Mã Phiếu', readonly=True, copy=False, index=True,
                       tracking=True, help='Mã tự sinh của phiếu yêu cầu lưu trữ (Vd: AR-00001).')
    ticket_id = fields.Many2one('crm.fnb.ticket', string='Vé (Ticket)', required=True,
                                readonly=True, help='Vé khiếu nại liên quan đến yêu cầu này.')
    ticket_code = fields.Char(related='ticket_id.code',
                              string='Mã Vé', readonly=True, store=True)
    ticket_name = fields.Char(related='ticket_id.name',
                              string='Tiêu đề Vé', readonly=True)
    branch_id = fields.Many2one(
        related='ticket_id.branch_id', string='Chi nhánh', readonly=True, store=True)

    reason = fields.Text(string='Lý do Lưu trữ', required=True, tracking=True,
                         help='Ghi rõ lý do tại sao muốn lưu trữ vé này (Vd: Khách hàng yêu cầu hủy, Trùng lặp...).')
    state = fields.Selection([
        ('draft', 'Nháp'),
        ('submitted', 'Chờ duyệt'),
        ('approved', 'Đã duyệt'),
        ('rejected', 'Từ chối'),
        ('cancelled', 'Đã hủy')
    ], string='Trạng thái', default='draft', tracking=True, help='Trạng thái phê duyệt của phiếu yêu cầu.')

    requester_id = fields.Many2one('res.users', string='Người yêu cầu',
                                   default=lambda self: self.env.user, readonly=True, help='Nhân viên tạo phiếu yêu cầu này.')
    approver_id = fields.Many2one('res.users', string='Người duyệt',
                                  readonly=True, help='Quản lý đã phê duyệt hoặc từ chối phiếu này.')

    approval_date = fields.Datetime(
        string='Ngày duyệt', readonly=True, help='Thời gian thực tế lúc quản lý thao tác duyệt/từ chối.')

    @api.model
    def _preview_next_archive_code(self):
        seq = self.env['ir.sequence'].sudo().search([('code', '=', 'crm.fnb.archive.request')], limit=1)
        if seq:
            return seq.get_next_char(seq.number_next_actual)
        return 'AR-00001'

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'name' in fields_list and not res.get('name'):
            res['name'] = self._preview_next_archive_code()
        return res

    @api.depends('name', 'ticket_code', 'ticket_name')
    def _compute_display_name(self):
        for rec in self:
            base_code = rec.name or 'AR-Mới'
            if rec.ticket_code and rec.ticket_name:
                rec.display_name = f"[{base_code}] {rec.ticket_code} - {rec.ticket_name}"
            elif rec.ticket_name:
                rec.display_name = f"[{base_code}] {rec.ticket_name}"
            else:
                rec.display_name = base_code

    @api.model_create_multi
    def create(self, vals_list):
        """Rào chắn Database: Ngăn chặn tạo nhiều phiếu nháp cho cùng 1 Ticket (Check 2)
        và tự động cấp mã AR-xxxxx từ ir.sequence."""
        for vals in vals_list:
            ticket_id = vals.get('ticket_id')
            if ticket_id:
                existing_request = self.search([
                    ('ticket_id', '=', ticket_id),
                    ('state', 'in', ['draft', 'submitted'])
                ], limit=1)
                if existing_request:
                    raise UserError(
                        _("Lỗi chống Spam: Ticket này đang có một phiếu yêu cầu lưu trữ khác. Không thể tạo thêm!"))
            vals['name'] = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.archive.request') or 'AR-00001'
        return super(CRMFNBArchiveRequest, self).create(vals_list)

    def action_cancel_draft(self):
        """Hủy bỏ phiếu lưu trữ ở dạng Nháp, giải phóng Ticket"""
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Chỉ có thể hủy phiếu khi đang ở trạng thái Nháp!"))
            is_om_or_admin = self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or \
                self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')
            if rec.requester_id != self.env.user and not is_om_or_admin:
                raise UserError(_("Chỉ người tạo phiếu hoặc Quản lý cấp cao (OM/Admin) mới có quyền hủy phiếu nháp này!"))
            rec.state = 'cancelled'
            rec.message_post(body=_("Phiếu yêu cầu lưu trữ nháp này đã bị hủy bỏ bởi %s.") % self.env.user.name)
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_submit(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Chỉ có thể gửi duyệt phiếu khi đang ở trạng thái Nháp!"))
            # Ràng buộc BM nếu người submit là BM
            is_om_or_admin = self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or \
                self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')
            is_bm = self.env.user.has_group('crm_fnb_customer_care.group_fnb_bm')
            if is_bm and not is_om_or_admin:
                if rec.branch_id and self.env.user not in rec.branch_id.manager_ids:
                    raise UserError(_("Quản lý chi nhánh chỉ được phép yêu cầu lưu trữ cho các vé thuộc chi nhánh do mình phụ trách!"))
                if rec.ticket_id.stage_code == 'new':
                    raise UserError(_("Vé đang ở trạng thái 'Mới' chưa được tiếp nhận xử lý. Quản lý chi nhánh vui lòng bấm 'Tiếp nhận sự cố' và ghi nhận phương án trước khi xin lưu trữ!"))

            rec.state = 'submitted'
            rec.ticket_id.sudo().is_archive_requested = True
            # Issue L22: Tạm hoãn và đánh dấu toàn bộ hoạt động nhắc việc trên Ticket
            activities = self.env['mail.activity'].sudo().search([
                ('res_model', '=', 'crm.fnb.ticket'),
                ('res_id', '=', rec.ticket_id.id),
            ])
            for act in activities:
                if not (act.summary or '').startswith('[TẠM HOÃN CHỜ DUYỆT LƯU TRỮ]'):
                    act.summary = f"[TẠM HOÃN CHỜ DUYỆT LƯU TRỮ] {act.summary or ''}".strip()
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_approve(self):
        for rec in self:
            if rec.requester_id == self.env.user:
                raise UserError(
                    _("Bạn không thể tự phê duyệt phiếu yêu cầu do chính mình tạo!"))
            rec.state = 'approved'
            rec.approver_id = self.env.user.id
            rec.approval_date = fields.Datetime.now()  # Ghi nhận thời gian thực lúc bấm nút
            user_name = self.env.user.name or _('Quản lý vận hành')
            ticket_sudo = rec.ticket_id.sudo()
            ticket_sudo.message_post(body=f"{user_name} đã phê duyệt Yêu cầu Lưu trữ [{rec.name}] cho Ticket này.")
            ticket_sudo.active = False
            ticket_sudo.is_archive_requested = False
            # Issue L22: Chuyển callback_status sang archived và hủy cờ recovery_needed
            ticket_sudo.callback_status = 'archived'
            ticket_sudo.is_recovery_needed = False
            ticket_sudo._cleanup_archived_ticket_activities()

    def action_reject(self):
        for rec in self:
            rec.state = 'rejected'
            rec.approver_id = self.env.user.id
            ticket_sudo = rec.ticket_id.sudo()
            ticket_sudo.is_archive_requested = False
            user_name = self.env.user.name or _('Quản lý vận hành')
            ticket_sudo.message_post(body=f"⚠️ {user_name} đã TỪ CHỐI Yêu cầu Lưu trữ [{rec.name}]. Ticket được mở lại trạng thái hoạt động bình thường.")
            # Issue L22: Phục hồi lại tóm tắt hoạt động nhắc việc
            activities = self.env['mail.activity'].sudo().search([
                ('res_model', '=', 'crm.fnb.ticket'),
                ('res_id', '=', rec.ticket_id.id),
            ])
            for act in activities:
                if (act.summary or '').startswith('[TẠM HOÃN CHỜ DUYỆT LƯU TRỮ] '):
                    act.summary = act.summary.replace('[TẠM HOÃN CHỜ DUYỆT LƯU TRỮ] ', '')
