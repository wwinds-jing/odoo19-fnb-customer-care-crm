# -*- coding: utf-8 -*-
import base64
import io
import secrets
from datetime import timedelta
import qrcode  # type: ignore[import-untyped]
from markupsafe import Markup
from odoo import api, exceptions, fields, models, _  # type: ignore[import-not-found]


class FnbBranch(models.Model):
    _name = 'fnb.branch'
    _description = 'F&B Branch Master Data'
    _inherit = ['mail.thread']
    _rec_names_search = ['code', 'name']

    # Tên chi nhánh (VD: Chi nhánh Q1)
    name = fields.Char(string='Tên Chi nhánh', required=True, tracking=True,
                       help='Nhập tên của chi nhánh F&B.')

    # Mã chi nhánh (Tự sinh CN-001 nếu bỏ trống, hoặc giữ mã gợi nhớ do Admin nhập như CN-Q1)
    code = fields.Char(string='Mã Chi nhánh', copy=False, index=True, tracking=True,
                       help='Mã nội bộ dùng để định danh chi nhánh (Vd: CN-001 hoặc CN-Q1). Để trống sẽ tự động cấp mã.')

    # Địa chỉ
    address = fields.Text(
        string='Địa chỉ', help='Địa chỉ vật lý của chi nhánh.')

    # Chuyển Many2one thành Many2many để linh hoạt cấu hình quản lý và map với Record Rule (Phase 1)
    manager_ids = fields.Many2many('res.users', string='Quản lý Chi nhánh', tracking=True,
                                   help='Những người dùng (User) có quyền quản lý toàn bộ dữ liệu của chi nhánh này.')

    # Trạng thái hoạt động
    active = fields.Boolean(string='Hoạt động', default=True,
                            help='Bỏ chọn để lưu trữ chi nhánh này.')

    # Liên kết với công ty mẹ, mặc định lấy công ty hiện tại của user đang đăng nhập
    company_id = fields.Many2one(
        'res.company',
        string='Công ty',
        required=True,
        default=lambda self: self.env.company,
        help='Công ty mẹ quản lý chi nhánh.'
    )

    # =========================================================================
    # GÓI 4 (PHASE 2): HỆ THỐNG QR CODE TĨNH CHI NHÁNH & XOAY VÒNG CHUYỂN TIẾP
    # =========================================================================
    qr_static_token = fields.Char(
        string='Token QR Hiện Hành', copy=False, index=True,
        help='Chuỗi token bảo mật URL-safe định danh cho mã QR tĩnh của chi nhánh.'
    )
    qr_static_url = fields.Char(
        string='Đường dẫn Đánh giá QR Tĩnh', compute='_compute_qr_static_url',
        help='Đường dẫn đầy đủ dùng để tạo mã QR dán tại bàn.'
    )
    qr_static_image = fields.Binary(
        string='Ảnh Mã QR Tĩnh', compute='_compute_qr_static_image',
        help='Hình ảnh mã QR độ phân giải cao dùng để in Standee.'
    )
    qr_rotation_mode = fields.Selection([
        ('manual', 'Thủ công (Chỉ đổi khi bấm nút)'),
        ('scheduled', 'Tự động xoay vòng theo chu kỳ'),
    ], string='Chế độ Xoay Vòng Mã', default='scheduled', tracking=True,
       help='Thủ công: Chỉ đổi token khi quản lý bấm nút. Tự động: Hệ thống tự động đổi mã theo số ngày quy định.')

    qr_rotation_days = fields.Integer(
        string='Chu kỳ Xoay Vòng (Ngày)', default=30, tracking=True,
        help='Số ngày hiệu lực của mã QR tĩnh trước khi xoay vòng tự động.'
    )
    qr_last_generated_at = fields.Datetime(
        string='Thời điểm Tạo Mã Gần Nhất', readonly=True, tracking=True
    )
    qr_next_rotation_date = fields.Date(
        string='Hạn Đổi Mã Tiếp Theo', readonly=True, tracking=True
    )
    qr_prev_token = fields.Char(
        string='Mã QR Chuyển Tiếp', copy=False, readonly=True,
        help='Mã QR cũ được giữ lại trong thời gian chuyển tiếp để khách quét mã chưa bị gián đoạn.'
    )
    qr_prev_token_expiry = fields.Datetime(
        string='Hạn Chót Mã QR Cũ', readonly=True,
        help='Sau mốc thời gian này, mã QR cũ sẽ chính thức bị vô hiệu hóa hoàn toàn.'
    )
    qr_survey_count = fields.Integer(
        string='Lượt Khảo Sát QR', compute='_compute_qr_survey_count',
        help='Tổng số lượt phản hồi khách hàng gửi từ mã QR tĩnh của chi nhánh này.'
    )

    @api.model
    def _generate_qr_token(self):
        """Sinh chuỗi Token bảo mật URL-safe 24 ký tự."""
        return secrets.token_urlsafe(18)

    def _compute_qr_static_url(self):
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url', 'http://localhost:8069').rstrip('/')
        for rec in self:
            token = rec.qr_static_token or ''
            branch_identifier = rec.code or str(rec.id)
            rec.qr_static_url = f"{base_url}/fnb/qr/branch/{branch_identifier}/{token}" if token else ''

    def _compute_qr_static_image(self):
        for rec in self:
            if not rec.qr_static_url:
                rec.qr_static_image = False
                continue
            qr = qrcode.QRCode(
                version=1,
                error_correction=qrcode.constants.ERROR_CORRECT_M,
                box_size=10,
                border=3,
            )
            qr.add_data(rec.qr_static_url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="#1f2937", back_color="#ffffff")
            buffer = io.BytesIO()
            img.save(buffer, format="PNG")
            rec.qr_static_image = base64.b64encode(buffer.getvalue())

    def _compute_qr_survey_count(self):
        Survey = self.env['crm.fnb.survey.response'].sudo()
        for rec in self:
            rec.qr_survey_count = Survey.search_count([
                ('branch_id', '=', rec.id),
                ('source', '=', 'qr_static'),
                ('state', '=', 'completed'),
            ])

    @api.model
    def _preview_next_branch_code(self):
        seq = self.env['ir.sequence'].sudo().search([('code', '=', 'fnb.branch')], limit=1)
        if seq:
            return seq.get_next_char(seq.number_next_actual)
        return 'CN-001'

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'code' in fields_list and not res.get('code'):
            res['code'] = self._preview_next_branch_code()
        if 'qr_static_token' in fields_list and not res.get('qr_static_token'):
            res['qr_static_token'] = self._generate_qr_token()
        if 'qr_last_generated_at' in fields_list and not res.get('qr_last_generated_at'):
            res['qr_last_generated_at'] = fields.Datetime.now()
        if 'qr_rotation_days' in fields_list and not res.get('qr_rotation_days'):
            ICP = self.env['ir.config_parameter'].sudo()
            res['qr_rotation_days'] = int(ICP.get_param('crm_fnb.qr_static_default_rotation_days', '30'))
        if 'qr_next_rotation_date' in fields_list and not res.get('qr_next_rotation_date'):
            days = res.get('qr_rotation_days') or 30
            res['qr_next_rotation_date'] = fields.Date.today() + timedelta(days=days)
        return res

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            if rec.code and rec.name and rec.code not in rec.name:
                rec.display_name = f"[{rec.code}] {rec.name}"
            else:
                rec.display_name = rec.name or rec.code or ''

    @api.constrains('code')
    def _check_unique_branch_code(self):
        for rec in self:
            if not rec.code or not rec.code.strip():
                continue
            clean = rec.code.strip().upper()
            dup = self.sudo().with_context(active_test=False).search([
                ('id', '!=', rec.id),
                ('code', '=ilike', clean),
            ], limit=1)
            if dup:
                raise exceptions.ValidationError(
                    _("Mã chi nhánh '%s' đã tồn tại cho chi nhánh '%s'. Vui lòng sử dụng mã khác!")
                    % (clean, dup.name)
                )

    @api.model_create_multi
    def create(self, vals_list):
        preview_code = self._preview_next_branch_code()
        ICP = self.env['ir.config_parameter'].sudo()
        default_days = int(ICP.get_param('crm_fnb.qr_static_default_rotation_days', '30'))

        for vals in vals_list:
            raw_code = (vals.get('code') or '').strip()
            if not raw_code or raw_code == preview_code:
                vals['code'] = self.env['ir.sequence'].sudo().next_by_code('fnb.branch') or 'CN-001'
            else:
                vals['code'] = raw_code.upper()

            if not vals.get('qr_static_token'):
                vals['qr_static_token'] = self._generate_qr_token()
            if not vals.get('qr_last_generated_at'):
                vals['qr_last_generated_at'] = fields.Datetime.now()
            if not vals.get('qr_rotation_days'):
                vals['qr_rotation_days'] = default_days
            if not vals.get('qr_next_rotation_date'):
                days = vals.get('qr_rotation_days') or default_days
                vals['qr_next_rotation_date'] = fields.Date.today() + timedelta(days=days)

        return super().create(vals_list)

    def action_regenerate_static_qr_now(self):
        """
        Làm mới mã QR Tĩnh thủ công ngay lập tức:
        - Kiểm tra quyền: Chỉ OM hoặc Admin mới được phép thực hiện (bảo mật thẩm quyền BM - Lỗi 4).
        - Hủy ngay hiệu lực mã cũ (Instant Invalidation, không áp dụng chuyển tiếp).
        - Sinh token mới, đặt lại thời hạn và ghi log Chatter rõ ràng ai vừa đổi mã.
        """
        self.ensure_one()
        if not (self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')):
            raise exceptions.AccessError(_("Chỉ Quản lý Vận hành (OM) hoặc Quản trị hệ thống (Admin) mới có quyền tạo mới hoặc thay đổi mã QR tĩnh của chi nhánh!"))

        now = fields.Datetime.now()
        today = fields.Date.today()
        days = self.qr_rotation_days or 30
        new_token = self._generate_qr_token()

        self.write({
            'qr_static_token': new_token,
            'qr_prev_token': False,
            'qr_prev_token_expiry': False,
            'qr_last_generated_at': now,
            'qr_next_rotation_date': today + timedelta(days=days),
        })

        user_name = self.env.user.name or _('Quản trị viên')
        chatter_msg = Markup(
            "<div style='border-left: 4px solid #f59e0b; padding-left: 10px;'>"
            "<b>LÀM MỚI MÃ QR TĨNH CHI NHÁNH (THỦ CÔNG)</b><br/>"
            "• <b>Người thực hiện:</b> %s<br/>"
            "• <b>Mã mới:</b> Đã kích hoạt có hiệu lực ngay lập tức.<br/>"
            "• <b>Mã cũ:</b> <i>Đã bị vô hiệu hóa hoàn toàn (Chống spam).</i><br/>"
            "• <b>Hạn xoay vòng tiếp theo:</b> %s"
            "</div>"
        ) % (user_name, (today + timedelta(days=days)).strftime('%d/%m/%Y'))
        self.message_post(body=chatter_msg, subtype_xmlid='mail.mt_note')

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Đã Làm Mới Mã QR Tĩnh!'),
                'message': _('Mã QR mới của chi nhánh đã được kích hoạt. Mã cũ bị vô hiệu hóa ngay lập tức.'),
                'type': 'success',
                'sticky': False,
            }
        }

    def action_bulk_generate_static_qr(self):
        """Hành động hàng loạt (Bulk Action) từ danh sách chi nhánh:
        Khởi tạo hoặc làm mới mã QR tĩnh cho tất cả chi nhánh được chọn trong List View.
        Chỉ OM hoặc Admin mới có thẩm quyền thực hiện (Lỗi 4).
        """
        if not (self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')):
            raise exceptions.AccessError(_("Chỉ Quản lý Vận hành (OM) hoặc Quản trị hệ thống (Admin) mới có quyền tạo mới hoặc thay đổi mã QR tĩnh của chi nhánh!"))

        now = fields.Datetime.now()
        today = fields.Date.today()
        count = 0
        user_name = self.env.user.name or _('Quản trị viên')
        ICP = self.env['ir.config_parameter'].sudo()
        default_days = int(ICP.get_param('crm_fnb.qr_static_default_rotation_days', '30'))

        for branch in self:
            days = branch.qr_rotation_days or default_days
            new_token = self._generate_qr_token()
            is_first_time = not bool(branch.qr_static_token)

            branch.write({
                'qr_static_token': new_token,
                'qr_prev_token': False,
                'qr_prev_token_expiry': False,
                'qr_last_generated_at': now,
                'qr_next_rotation_date': today + timedelta(days=days),
            })
            count += 1

            title = "KHỞI TẠO MÃ QR TĨNH BAN ĐẦU (HÀNG LOẠT)" if is_first_time else "LÀM MỚI MÃ QR TĨNH HÀNG LOẠT"
            color = "#10b981" if is_first_time else "#f59e0b"
            chatter_msg = Markup(
                "<div style='border-left: 4px solid %s; padding-left: 10px;'>"
                "🔄 <b>%s</b><br/>"
                "• <b>Người thực hiện:</b> %s<br/>"
                "• <b>Mã mới:</b> Đã kích hoạt sẵn sàng in ấn Standee.<br/>"
                "• <b>Hạn xoay vòng tiếp theo:</b> %s"
                "</div>"
            ) % (color, title, user_name, (today + timedelta(days=days)).strftime('%d/%m/%Y'))
            branch.message_post(body=chatter_msg, subtype_xmlid='mail.mt_note')

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Khởi Tạo / Làm Mới Mã QR Hàng Loạt!'),
                'message': _('Đã cấp mã QR tĩnh thành công cho %s chi nhánh được chọn.') % count,
                'type': 'success',
                'sticky': False,
            }
        }

    @api.model
    def _cron_auto_rotate_branch_qr(self):
        """
        Cronjob Hàng Đêm: Tự động xoay vòng mã QR Tĩnh theo chu kỳ:
        - Giữ mã cũ trong thời gian chuyển tiếp (qr_grace_period_hours).
        - Sinh mã mới và gửi Activity To-Do nhắc Quản lý Chi nhánh (BM) in Standee mới.
        """
        today = fields.Date.today()
        now = fields.Datetime.now()
        ICP = self.env['ir.config_parameter'].sudo()
        grace_hours = int(ICP.get_param('crm_fnb.qr_grace_period_hours', '24'))

        branches = self.search([
            ('active', '=', True),
            ('qr_rotation_mode', '=', 'scheduled'),
            '|',
            ('qr_next_rotation_date', '<=', today),
            ('qr_static_token', '=', False),
        ])

        todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        if not todo_type:
            todo_type = self.env['mail.activity.type'].sudo().search([], limit=1)

        rotated_count = 0
        for branch in branches:
            current_token = branch.qr_static_token
            new_token = self._generate_qr_token()
            days = branch.qr_rotation_days or 30
            expiry_dt = now + timedelta(hours=grace_hours)

            branch.write({
                'qr_prev_token': current_token,
                'qr_prev_token_expiry': expiry_dt,
                'qr_static_token': new_token,
                'qr_last_generated_at': now,
                'qr_next_rotation_date': today + timedelta(days=days),
            })
            rotated_count += 1

            # Ghi log Chatter
            chatter_msg = Markup(
                "<div style='border-left: 4px solid #3b82f6; padding-left: 10px;'>"
                "<b>TỰ ĐỘNG XOAY VÒNG MÃ QR THEO CHU KỲ (HỆ THỐNG)</b><br/>"
                "• <b>Mã mới:</b> Đã kích hoạt.<br/>"
                "• <b>Mã QR cũ:</b> Vẫn hoạt động đến hết <b>%s</b> để BM kịp thay Standee QR mới.<br/>"
                "• <b>Chu kỳ kế tiếp:</b> %s"
                "</div>"
            ) % (
                fields.Datetime.context_timestamp(branch, expiry_dt).strftime('%d/%m/%Y %H:%M'),
                (today + timedelta(days=days)).strftime('%d/%m/%Y')
            )
            branch.message_post(body=chatter_msg, subtype_xmlid='mail.mt_note')

            # Tạo To-Do Activity cho các Quản lý chi nhánh
            for manager in branch.manager_ids.filtered(lambda u: u.active):
                self.env['mail.activity'].sudo().create({
                    'res_id': branch.id,
                    'res_model_id': self.env['ir.model']._get_id('fnb.branch'),
                    'activity_type_id': todo_type.id if todo_type else False,
                    'summary': f"In Standee QR mới cho {branch.name}",
                    'note': Markup(
                        "<p>Mã QR tại bàn của chi nhánh đã được tự động làm mới theo định kỳ.<br/>"
                        "Mã QR cũ vẫn được chấp nhận đến <b>%s</b>. Vui lòng in và cập nhật Standee QR mới tại quán!</p>"
                    ) % fields.Datetime.context_timestamp(branch, expiry_dt).strftime('%d/%m/%Y %H:%M'),
                    'user_id': manager.id,
                    'date_deadline': today + timedelta(days=1),
                })

        return rotated_count

    def action_view_qr_surveys(self):
        """Mở danh sách các khảo sát thu thập từ QR Tĩnh của chi nhánh."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Khảo Sát Từ QR Bàn: %s') % self.name,
            'res_model': 'crm.fnb.survey.response',
            'view_mode': 'graph,pivot,list,form',
            'domain': [('branch_id', '=', self.id), ('source', '=', 'qr_static'), ('state', '=', 'completed')],
            'context': {
                'default_branch_id': self.id,
                'default_source': 'qr_static',
            },
        }

    def action_print_standee(self):
        """Kích hoạt in ấn phẩm Standee A5 cho chi nhánh."""
        self.ensure_one()
        report = self.env.ref('crm_fnb_customer_care.action_report_branch_qr_standee', raise_if_not_found=False)
        if report:
            return report.report_action(self)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Thông Báo'),
                'message': _('Đang chuẩn bị mẫu in Standee QR...'),
                'type': 'info',
                'sticky': False,
            }
        }
