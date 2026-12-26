# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError


class CRMFNBMilestoneRule(models.Model):
    """Mốc Nhắc Lịch Kỷ Niệm Năm Đầu (First Year Milestone Rule).
    Cho phép Quản Lý Vận Hành (OM) và Admin tự do thêm, sửa, xóa, sắp xếp các mốc
    kỷ niệm ngày hoặc tháng trong năm đầu đồng hành của khách hàng F&B.
    """
    _name = 'crm.fnb.milestone.rule'
    _description = 'Mốc Nhắc Lịch Kỷ Niệm Năm Đầu'
    _order = 'sequence, effective_days, id'

    sequence = fields.Integer(string="Thứ Tự", default=10)
    name = fields.Char(string="Tên Mốc Kỷ Niệm", required=True)
    interval_number = fields.Integer(string="Khoảng Thời Gian", required=True, default=1)
    interval_unit = fields.Selection([
        ('days', 'Ngày'),
        ('months', 'Tháng'),
    ], string="Đơn Vị", required=True, default='months')
    effective_days = fields.Integer(
        string="Số Ngày Quy Đổi",
        compute='_compute_effective_days',
        store=True,
        readonly=False,
        help="Số ngày thực tế tính từ ngày gia nhập (0 < ngày <= 365)."
    )
    template_id = fields.Many2one(
        'crm.fnb.survey.template',
        string="Mẫu Email Riêng Cho Mốc",
        domain="[('template_type', 'in', ['milestone', 'thank_you'])]",
        help="Nếu chọn, sẽ dùng mẫu này thay cho mẫu mặc định của toàn hệ thống."
    )
    note = fields.Char(
        string="Ghi Chú Vận Hành / Quà Tặng",
        help="Ghi chú nội bộ cho CSKH về kịch bản chăm sóc hoặc phần quà tại mốc này."
    )
    active = fields.Boolean(string="Kích Hoạt", default=True)
    config_id = fields.Many2one('crm.fnb.operational.config', string="Cấu Hình Vận Hành", ondelete='cascade')
    company_id = fields.Many2one('res.company', string="Công Ty", default=lambda self: self.env.company)

    @api.depends('interval_number', 'interval_unit')
    def _compute_effective_days(self):
        for rec in self:
            if rec.interval_unit == 'months':
                if rec.interval_number == 12:
                    rec.effective_days = 365
                else:
                    rec.effective_days = (rec.interval_number or 0) * 30
            else:
                rec.effective_days = rec.interval_number or 0

    @api.onchange('interval_number', 'interval_unit')
    def _onchange_interval(self):
        if self.interval_number:
            unit_str = "tháng" if self.interval_unit == 'months' else "ngày"
            if not self.name or self.name.startswith("Kỷ niệm"):
                self.name = f"Kỷ niệm {self.interval_number} {unit_str}"

    @api.constrains('effective_days')
    def _check_effective_days(self):
        for rec in self:
            if rec.effective_days <= 0 or rec.effective_days > 365:
                raise ValidationError(
                    _("Số ngày quy đổi của mốc năm đầu phải nằm trong khoảng từ 1 đến 365 ngày (thực tế: %s ngày).")
                    % rec.effective_days
                )

    @api.constrains('effective_days', 'active', 'config_id')
    def _check_unique_effective_days(self):
        for rec in self:
            if not rec.active:
                continue
            duplicates = self.search([
                ('id', '!=', rec.id),
                ('active', '=', True),
                ('effective_days', '=', rec.effective_days),
            ])
            if duplicates:
                raise ValidationError(
                    _("Đã tồn tại mốc kỷ niệm %s ngày ('%s'). Vui lòng không tạo trùng lặp số ngày!")
                    % (rec.effective_days, duplicates[0].name)
                )


class CrmFnbOperationalConfig(models.Model):
    """Bảng Điều Khiển Thiết Lập Vận Hành F&B CRM (Persistent Singleton).
    Lưu trữ cấu hình vận hành vĩnh viễn trong cơ sở dữ liệu, đồng thời đồng bộ hai chiều
    với ir.config_parameter để đảm bảo hiệu suất và khả năng tương thích toàn diện.
    """
    _name = 'crm.fnb.operational.config'
    _description = 'Thiết Lập Vận Hành F&B CRM'
    _rec_name = 'name'

    name = fields.Char(
        string="Tên Cấu Hình",
        default="Thiết Lập Vận Hành F&B CRM",
        readonly=True
    )

    @api.depends()
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = _('Thiết Lập Vận Hành F&B CRM')

    # =========================================================================
    # 1. KHUNG GIỜ ĐÓNG BĂNG BAN ĐÊM (COURTESY NIGHT FREEZE)
    # =========================================================================
    courtesy_freeze_enabled = fields.Boolean(
        string="Bật Đóng Băng Cuộc Gọi Ban Đêm (Courtesy Night Freeze)",
        default=True,
        help="Tự động tạm dừng đếm ngược SLA cuộc gọi cứu vãn trong khung giờ ban đêm để tránh làm phiền khách hàng."
    )
    courtesy_freeze_start = fields.Float(
        string="Giờ Bắt Đầu Đóng Băng (Tối)",
        default=21.0,
        help="Mốc thời gian bắt đầu đóng băng SLA (Ví dụ: 21.0 tương đương 21:00 tối)."
    )
    courtesy_freeze_end = fields.Float(
        string="Giờ Kết Thúc Đóng Băng (Sáng)",
        default=8.5,
        help="Mốc thời gian kết thúc đóng băng và tiếp tục tính SLA (Ví dụ: 8.5 tương đương 08:30 sáng hôm sau)."
    )

    # =========================================================================
    # 2. CHÍNH SÁCH MÃ QR TĨNH CHI NHÁNH
    # =========================================================================
    qr_static_default_rotation_days = fields.Integer(
        string="Chu Kỳ Xoay Vòng QR Tĩnh (Ngày)",
        default=30,
        help="Số ngày mặc định một mã QR Tĩnh chi nhánh có hiệu lực trước khi đến hạn xoay vòng."
    )
    qr_grace_period_hours = fields.Integer(
        string="Thời Gian Chuyển Tiếp Mã QR Cũ (Giờ)",
        default=24,
        help="Thời gian cho phép mã QR cũ vẫn có hiệu lực sau khi đổi mã mới để BM kịp in ấn thay thế."
    )
    auto_create_customer_from_survey = fields.Boolean(
        string="Tự Động Tạo Khách Hàng Từ Khảo Sát",
        default=True,
        help="Tự động khởi tạo hồ sơ Khách hàng F&B (res.partner) khi khách gửi đánh giá có SĐT hoặc Email hợp lệ."
    )

    # =========================================================================
    # 3. MỐC NHẮC LỊCH NĂM ĐẦU (FIRST YEAR MILESTONES)
    # =========================================================================
    milestone_rule_ids = fields.One2many(
        'crm.fnb.milestone.rule',
        'config_id',
        string="Danh Sách Mốc Năm Đầu"
    )
    first_year_milestone_days = fields.Char(
        string="Mốc Ngày Nhắc Lịch Năm Đầu (Tóm tắt)",
        compute='_compute_first_year_milestone_days',
        store=True,
        readonly=True,
        help="Tự động đồng bộ từ danh sách các mốc năm đầu đang kích hoạt."
    )
    milestone_auto_email = fields.Boolean(
        string="Tự Động Gửi Email Tri Ân Mốc",
        default=False,
        help="Mặc định TẮT để tránh làm phiền khách. Khi bật, hệ thống tự động gửi email tri ân theo mẫu khi khách đạt mốc."
    )
    milestone_template_id = fields.Many2one(
        'crm.fnb.survey.template',
        string="Mẫu Email Tri Ân Mốc Năm Đầu",
        domain="[('template_type', 'in', ['milestone', 'thank_you'])]",
        help="Mẫu thông điệp tri ân chung dùng khi gửi email chúc mừng mốc năm đầu của khách hàng."
    )

    @api.depends('milestone_rule_ids.effective_days', 'milestone_rule_ids.active')
    def _compute_first_year_milestone_days(self):
        for rec in self:
            active_rules = rec.milestone_rule_ids.filtered(lambda r: r.active and 0 < r.effective_days <= 365)
            if active_rules:
                days = sorted(set(active_rules.mapped('effective_days')))
                rec.first_year_milestone_days = ','.join(str(d) for d in days)
            else:
                rec.first_year_milestone_days = '30,90,180,365'

    # =========================================================================
    # 4. CHĂM SÓC SINH NHẬT KHÁCH HÀNG
    # =========================================================================
    birthday_auto_email = fields.Boolean(
        string="Tự Động Gửi Email Chúc Mừng Sinh Nhật",
        default=False,
        help="Mặc định TẮT để tránh làm phiền khách. Khi bật, hệ thống tự động gửi email vào ngày sinh nhật."
    )
    birthday_lead_days = fields.Integer(
        string="Báo Trước Sinh Nhật (Ngày)",
        default=3,
        help="Số ngày nhắc trước trên Calendar F&B để CSKH chủ động chuẩn bị quà/lời chúc."
    )
    birthday_template_id = fields.Many2one(
        'crm.fnb.survey.template',
        string="Mẫu Email Chúc Mừng Sinh Nhật",
        domain="[('template_type', 'in', ['birthday', 'thank_you'])]",
        help="Mẫu thông điệp thư cảm ơn / chúc mừng dùng khi gửi lời chúc sinh nhật khách hàng."
    )
    birthday_care_tier_ids = fields.Many2many(
        'crm.fnb.customer.tier',
        'crm_fnb_op_config_tier_rel',
        'config_id',
        'tier_id',
        string="Hạng Khách Hàng Áp Dụng Chăm Sóc Sinh Nhật",
        help="Chọn các hạng thẻ khách hàng được ưu tiên chăm sóc sinh nhật (để trống = áp dụng tất cả)."
    )

    # =========================================================================
    # 5. CẢNH BÁO TRƯỚC KHI RỚT HẠNG
    # =========================================================================
    downgrade_warning_enabled = fields.Boolean(
        string="Bật Cảnh Báo Sớm Trước Khi Rớt Hạng",
        default=True,
        help="Tự động cảnh báo và gửi email giữ chân trước khi khách hàng bị giáng hạng thẻ."
    )
    downgrade_warning_days = fields.Integer(
        string="Báo Trước Khi Rớt Hạng (Ngày)",
        default=30,
        help="Số ngày báo trước mốc hạ hạng (Mặc định: 30 ngày)."
    )
    downgrade_warning_template_id = fields.Many2one(
        'crm.fnb.survey.template',
        string="Mẫu Email Cảnh Báo Rớt Hạng",
        domain="[('template_type', 'in', ['downgrade_warning', 'thank_you'])]",
        help="Mẫu thư thông báo và mời khách ghé nhà hàng trước khi bị rớt hạng thẻ."
    )

    # =========================================================================
    # ĐỒNG BỘ HAI CHIỀU VỚI IR.CONFIG_PARAMETER
    # =========================================================================
    def _sync_to_config_parameters(self):
        """Đồng bộ toàn bộ tham số vào ir.config_parameter để phục vụ các Cronjob."""
        self.ensure_one()
        ICP = self.env['ir.config_parameter'].sudo()

        ICP.set_param('crm_fnb.courtesy_freeze_enabled', str(self.courtesy_freeze_enabled))
        ICP.set_param('crm_fnb.courtesy_freeze_start', str(self.courtesy_freeze_start))
        ICP.set_param('crm_fnb.courtesy_freeze_end', str(self.courtesy_freeze_end))

        ICP.set_param('crm_fnb.qr_static_default_rotation_days', str(self.qr_static_default_rotation_days))
        ICP.set_param('crm_fnb.qr_grace_period_hours', str(self.qr_grace_period_hours))
        ICP.set_param('crm_fnb.auto_create_customer_from_survey', str(self.auto_create_customer_from_survey))

        ICP.set_param('crm_fnb.first_year_milestone_days', self.first_year_milestone_days or '30,90,180,365')
        ICP.set_param('crm_fnb.milestone_auto_email', str(self.milestone_auto_email))
        ICP.set_param('crm_fnb.milestone_template_id', str(self.milestone_template_id.id if self.milestone_template_id else ''))

        ICP.set_param('crm_fnb.birthday_auto_email', str(self.birthday_auto_email))
        ICP.set_param('crm_fnb.birthday_lead_days', str(self.birthday_lead_days))
        ICP.set_param('crm_fnb.birthday_template_id', str(self.birthday_template_id.id if self.birthday_template_id else ''))

        tier_ids = self.birthday_care_tier_ids.ids
        ICP.set_param('crm_fnb.birthday_care_tier_ids', ','.join(map(str, tier_ids)))

        ICP.set_param('crm_fnb.downgrade_warning_enabled', str(self.downgrade_warning_enabled))
        ICP.set_param('crm_fnb.downgrade_warning_days', str(self.downgrade_warning_days))
        ICP.set_param('crm_fnb.downgrade_warning_template_id', str(self.downgrade_warning_template_id.id if self.downgrade_warning_template_id else ''))

    @api.model_create_multi
    def create(self, vals_list):
        existing = self.search([], order='id asc', limit=1)
        if existing:
            self.check_access('write')
            merged_vals = {}
            for vals in vals_list:
                if vals:
                    merged_vals.update(vals)
            if merged_vals:
                existing.write(merged_vals)
            else:
                existing._sync_to_config_parameters()
            return existing
        records = super().create(vals_list)
        for rec in records:
            rec._sync_to_config_parameters()
        return records

    def write(self, vals):
        res = super().write(vals)
        for rec in self:
            rec._sync_to_config_parameters()
        return res

    def action_save_config(self):
        self.ensure_one()
        if not (self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or
                self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')):
            raise AccessError(_("Chỉ Quản Lý Vận Hành (OM) hoặc Quản Trị Viên mới có quyền lưu Thiết Lập Vận Hành!"))

        self._sync_to_config_parameters()

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Lưu Thành Công!'),
                'message': _('Đã cập nhật toàn bộ tham số Thiết Lập Vận Hành F&B CRM.'),
                'type': 'success',
                'sticky': False,
            }
        }

    @api.model
    def get_config(self):
        """Lấy bản ghi Singleton cấu hình vận hành (nếu chưa có thì tự sinh)."""
        config = self.search([], order='id asc', limit=1)
        if not config:
            config = self.create({'name': 'Thiết Lập Vận Hành F&B CRM'})
        return config

    @api.model
    def get_operational_config_action(self):
        """Action Server hỗ trợ mở Form Thiết Lập Vận Hành luôn trỏ vào bản ghi Singleton."""
        config = self.get_config()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Thiết Lập Vận Hành F&B CRM'),
            'res_model': 'crm.fnb.operational.config',
            'res_id': config.id,
            'view_mode': 'form',
            'target': 'current',
        }

    @api.model
    def _init_default_operational_config(self):
        """Helper khởi tạo hoặc đồng bộ dữ liệu mặc định sau khi nâng cấp module."""
        config = self.get_config()
        # 1. Gán default templates nếu chưa có
        if not config.milestone_template_id:
            tpl_ms = self.env.ref('crm_fnb_customer_care.survey_tpl_milestone', raise_if_not_found=False)
            if tpl_ms:
                config.milestone_template_id = tpl_ms.id
        if not config.birthday_template_id:
            tpl_bday = self.env.ref('crm_fnb_customer_care.survey_tpl_birthday', raise_if_not_found=False)
            if tpl_bday:
                config.birthday_template_id = tpl_bday.id
        if not config.downgrade_warning_template_id:
            tpl_dg = self.env.ref('crm_fnb_customer_care.survey_tpl_downgrade_warning', raise_if_not_found=False)
            if tpl_dg:
                config.downgrade_warning_template_id = tpl_dg.id

        # 2. Khởi tạo 4 mốc chuẩn F&B nếu bảng mốc đang trống
        if not config.milestone_rule_ids:
            default_rules = [
                {'name': 'Kỷ niệm 1 tháng', 'interval_number': 1, 'interval_unit': 'months', 'effective_days': 30, 'sequence': 10, 'note': 'Tri ân tháng đầu tiên gia nhập'},
                {'name': 'Kỷ niệm 3 tháng', 'interval_number': 3, 'interval_unit': 'months', 'effective_days': 90, 'sequence': 20, 'note': 'Tri ân quý đầu tiên đồng hành'},
                {'name': 'Kỷ niệm 6 tháng', 'interval_number': 6, 'interval_unit': 'months', 'effective_days': 180, 'sequence': 30, 'note': 'Tri ân nửa năm gắn kết'},
                {'name': 'Kỷ niệm 1 năm', 'interval_number': 12, 'interval_unit': 'months', 'effective_days': 365, 'sequence': 40, 'note': 'Tri ân tròn 1 năm đồng hành'},
            ]
            for r_vals in default_rules:
                r_vals['config_id'] = config.id
                self.env['crm.fnb.milestone.rule'].create(r_vals)

        config._sync_to_config_parameters()
