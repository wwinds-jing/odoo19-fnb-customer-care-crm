import secrets
import logging
import html
from dateutil.relativedelta import relativedelta
from odoo import models, fields, api, exceptions, _  # type: ignore[reportMissingImports]
from markupsafe import Markup

_logger = logging.getLogger(__name__)


class CRMFNBSurveyTemplate(models.Model):
    _name = 'crm.fnb.survey.template'
    _description = 'F&B Survey & Thank-You Template'
    _order = 'sequence, id'

    name = fields.Char(
        string='Tên Mẫu Thông Điệp', required=True, translate=True,
        help='Tên mẫu khảo sát CSAT/NPS hoặc mẫu thư cảm ơn tri ân khách hàng.')
    code = fields.Char(
        string='Mã Mẫu', copy=False, index=True,
        help='Mã định danh nội bộ của mẫu (VD: TPL_SURVEY_DINEIN, TPL_SURVEY_DELIVERY, TPL_THANK_YOU).')
    sequence = fields.Integer(string='Thứ tự ưu tiên', default=10)
    template_type = fields.Selection([
        ('survey', 'Mẫu Khảo Sát Hài Lòng (CSAT & NPS)'),
        ('thank_you', 'Mẫu Thư Cảm Ơn / Tri Ân Khách Hàng'),
        ('birthday', 'Mẫu Thư Chúc Mừng Sinh Nhật Khách Hàng'),
        ('milestone', 'Mẫu Thư Kỷ Niệm Mốc Năm Đầu'),
        ('downgrade_warning', 'Mẫu Thư Cảnh Báo Sắp Rớt Hạng'),
    ], string='Loại Mẫu', required=True, default='survey')
    channel_context = fields.Selection([
        ('all', 'Mọi kênh (Mặc định / Fallback)'),
        ('dine_in', 'Tại bàn (POS / QR Tại Bàn)'),
        ('delivery', 'Giao hàng (App Delivery / GrabFood / ShopeeFood)'),
        ('booking', 'Đặt bàn / Hotline / Mạng xã hội'),
    ], string='Ngữ cảnh Kênh áp dụng', required=True, default='all')
    is_default = fields.Boolean(
        string='Mẫu Mặc Định (Fallback)', default=False,
        help='Nếu loại vé không gắn mẫu riêng hoặc mẫu bị lưu trữ, hệ thống tự động chọn mẫu mặc định này (EC-03).')
    active = fields.Boolean(string='Hoạt động', default=True)

    email_subject = fields.Char(
        string='Tiêu đề Email', required=True,
        default='[{ma_ve}] Nhà hàng {chi_nhanh} mong nhận được đánh giá từ {ten_khach_hang}')
    intro_message = fields.Html(
        string='Nội dung Thông điệp / Thư',
        help='Hỗ trợ các placeholder động: {ten_khach_hang}, {chi_nhanh}, {ma_ve}, {ngay_dung_bua}, {link_khao_sat}')
    csat_question = fields.Char(
        string='Câu hỏi CSAT (1 - 5 Sao)',
        default='Bạn đánh giá thế nào về trải nghiệm và cách nhà hàng giải quyết phản hồi của bạn?')
    nps_question = fields.Char(
        string='Câu hỏi NPS (0 - 10 Điểm)',
        default='Trên thang điểm từ 0 đến 10, bạn có sẵn lòng giới thiệu nhà hàng cho bạn bè hoặc người thân không?')
    feedback_placeholder = fields.Char(
        string='Gợi ý ô nhập Góp ý',
        default='Chia sẻ thêm cảm nhận của bạn để chúng tôi phục vụ bạn tốt hơn trong những lần tới...')

    @api.model
    def get_contextual_template(self, template_type='survey', ticket=None, source=None):
        """
        Tìm mẫu phù hợp theo loại mẫu & ngữ cảnh kênh của Ticket hoặc nguồn Survey.
        Thứ tự ưu tiên 3 tầng chuẩn hóa (EC-03):
        1. Mẫu chuyên biệt gán trực tiếp trên Loại vé (ticket_type_id.survey_template_id).
        2. Mẫu theo ngữ cảnh kênh cụ thể (channel_context == channel).
        3. Mẫu mặc định hệ thống (is_default == True) hoặc theo sequence.
        """
        if ticket and ticket.ticket_type_id and ticket.ticket_type_id.survey_template_id:
            tpl = ticket.ticket_type_id.survey_template_id
            if tpl.active and tpl.template_type == template_type:
                return tpl

        effective_source = (ticket.source if ticket and ticket.source else source)
        channel = 'all'
        if effective_source:
            if effective_source in ('pos', 'qr_static', 'qr_dynamic'):
                channel = 'dine_in'
            elif effective_source in ('delivery',):
                channel = 'delivery'
            elif effective_source in ('booking', 'call_center', 'email'):
                channel = 'booking'
            elif effective_source in ('other',):
                channel = 'all'

        if channel != 'all':
            tpl = self.search([
                ('active', '=', True),
                ('template_type', '=', template_type),
                ('channel_context', '=', channel),
            ], order='is_default desc, sequence asc, id asc', limit=1)
            if tpl:
                return tpl

        tpl = self.search([
            ('active', '=', True),
            ('template_type', '=', template_type),
            ('is_default', '=', True),
        ], order='sequence asc, id asc', limit=1)
        if tpl:
            return tpl

        return self.search([
            ('active', '=', True),
            ('template_type', '=', template_type),
        ], order='sequence asc, id asc', limit=1)

    def _build_placeholder_map(self, ticket, survey_response=None):
        customer_name = (
            ticket.partner_name
            or (ticket.partner_id.name if ticket.partner_id else '')
            or _('Quý khách')
        )
        branch_name = ticket.branch_id.name if ticket.branch_id else _('Hệ thống Nhà hàng F&B')
        ticket_code = ticket.code or f"TK-{ticket.id:05d}"
        today = fields.Date.context_today(ticket)
        meal_date = today.strftime('%d/%m/%Y') if today else ''
        survey_url = survey_response.survey_url if survey_response else ''
        return {
            '{ten_khach_hang}': customer_name,
            '{chi_nhanh}': branch_name,
            '{ma_ve}': ticket_code,
            '{ngay_dung_bua}': meal_date,
            '{link_khao_sat}': survey_url,
        }

    def render_subject(self, ticket, survey_response=None):
        self.ensure_one()
        subject = self.email_subject or '[{ma_ve}] Thông báo từ {chi_nhanh}'
        for k, v in self._build_placeholder_map(ticket, survey_response).items():
            subject = subject.replace(k, str(v or ''))
        return subject

    def render_body(self, ticket, survey_response=None):
        self.ensure_one()
        body = str(self.intro_message or '')
        for k, v in self._build_placeholder_map(ticket, survey_response).items():
            body = body.replace(k, str(v or ''))
        return body

    def _build_partner_placeholder_map(self, partner):
        customer_name = partner.name or _('Quý khách')
        branch_name = partner.fnb_branch_id.name if partner.fnb_branch_id else _('Hệ thống Nhà hàng F&B')
        tier_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else _('Thành viên')
        return {
            '{ten_khach_hang}': customer_name,
            '{chi_nhanh}': branch_name,
            '{hang_thanh_vien}': tier_name,
        }

    def render_birthday_subject(self, partner):
        self.ensure_one()
        subject = self.email_subject or 'Chúc mừng sinh nhật {ten_khach_hang}! Quà tặng tri ân từ {chi_nhanh}'
        for k, v in self._build_partner_placeholder_map(partner).items():
            subject = subject.replace(k, str(v or ''))
        return subject

    def render_birthday_body(self, partner):
        self.ensure_one()
        body = str(self.intro_message or '')
        for k, v in self._build_partner_placeholder_map(partner).items():
            body = body.replace(k, str(v or ''))
        return body

    def _build_unified_placeholder_map(self, partner=None, ticket=None, extra_context=None):
        """Xây dựng từ điển placeholder động toàn diện cho mọi loại mẫu thư F&B."""
        p_map = {}
        if partner:
            branch_name = partner.fnb_branch_id.name if partner.fnb_branch_id else _('Hệ thống Nhà hàng F&B')
            tier_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else _('Thành viên')
            company_name = partner.company_id.name if partner.company_id else _('F&B Restaurant')
            p_map.update({
                '{ten_khach_hang}': partner.name or _('Quý khách'),
                '{partner_name}': partner.name or _('Quý khách'),
                '{chi_nhanh}': branch_name,
                '{branch_name}': branch_name,
                '{hang_thanh_vien}': tier_name,
                '{hang_hien_tai}': tier_name,
                '{tier_name}': tier_name,
                '{company_name}': company_name,
            })
            if partner.fnb_join_date:
                p_map['{ngay_gia_nhap}'] = partner.fnb_join_date.strftime('%d/%m/%Y')
        if ticket:
            p_map.update(self._build_placeholder_map(ticket))
        if extra_context:
            for k, v in extra_context.items():
                key = f"{{{k}}}" if not (k.startswith('{') and k.endswith('}')) else k
                p_map[key] = str(v if v is not False and v is not None else '')
        return p_map

    def render_template_text(self, text, partner=None, ticket=None, extra_context=None):
        """Render placeholder trong một chuỗi văn bản bất kỳ một cách an toàn."""
        if not text:
            return ""
        rendered = str(text)
        placeholder_map = self._build_unified_placeholder_map(partner=partner, ticket=ticket, extra_context=extra_context)
        for k, v in placeholder_map.items():
            rendered = rendered.replace(k, str(v if v is not None else ''))
        return rendered


class CRMFNBSurveyResponse(models.Model):
    _name = 'crm.fnb.survey.response'
    _description = 'Phiếu Khảo Sát Hài Lòng F&B'
    _inherit = ['mail.thread']
    _order = 'create_date desc, id desc'
    _rec_names_search = ['code', 'ticket_code', 'partner_name', 'token']

    @api.model
    def _generate_secure_token(self):
        return secrets.token_hex(16)  # 32 hex chars URL-safe

    @api.model
    def _preview_next_survey_code(self):
        seq = self.env['ir.sequence'].sudo().search(
            [('code', '=', 'crm.fnb.survey.response')], limit=1)
        if seq:
            return seq.get_next_char(seq.number_next_actual)
        return 'New'

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'code' in fields_list and (not res.get('code') or res.get('code') == 'New'):
            res['code'] = self._preview_next_survey_code()
        return res

    code = fields.Char(
        string='Mã Khảo Sát', required=True, readonly=True, copy=False,
        default='New', index=True,
        help='Mã phiếu khảo sát tự sinh (VD: KS-00001).')
    token = fields.Char(
        string='Token Bảo Mật (32 ký tự)', required=True, readonly=True,
        copy=False, index=True, default=_generate_secure_token,
        help='Chuỗi Token 32 ký tự ngẫu nhiên bảo mật dùng trên URL /fnb/survey/<token>.')

    ticket_id = fields.Many2one(
        'crm.fnb.ticket', string='Phiếu Sự Cố', required=False,
        ondelete='set null', index=True, tracking=True)
    ticket_code = fields.Char(
        related='ticket_id.code', string='Mã Vé Sự Cố', store=True, readonly=True)
    partner_id = fields.Many2one(
        'res.partner', string='Khách Hàng',
        compute='_compute_partner_id', store=True, readonly=False, index=True)
    fnb_customer_code = fields.Char(
        related='partner_id.fnb_customer_code', string='Mã KH', store=True, readonly=True)
    partner_name = fields.Char(
        string='Tên Khách Hàng', compute='_compute_ticket_customer_info',
        store=True, readonly=False)
    email = fields.Char(
        string='Email Khách Hàng', compute='_compute_ticket_customer_info',
        store=True, readonly=False)
    phone = fields.Char(
        string='Số Điện Thoại', compute='_compute_ticket_customer_info',
        store=True, readonly=False)
    branch_id = fields.Many2one(
        'fnb.branch', string='Chi Nhánh',
        compute='_compute_branch_id', store=True, readonly=False, index=True)
    source = fields.Selection([
        ('ticket_close', 'Sau khi đóng vé'),
        ('qr_static', 'QR Tĩnh Chi Nhánh'),
        ('qr_dynamic', 'QR Động Bill POS'),
        ('pos', 'POS'),
        ('call_center', 'Tổng đài'),
        ('email', 'Email'),
        ('delivery', 'Giao hàng / App Delivery'),
        ('booking', 'Đặt bàn / Hotline'),
        ('other', 'Khác'),
    ], string='Kênh Tiếp Nhận', compute='_compute_source', store=True, readonly=False, default='ticket_close')
    pos_order_id = fields.Many2one(
        'pos.order', string='Đơn hàng POS', store=True, index=True, ondelete='set null')
    template_id = fields.Many2one(
        'crm.fnb.survey.template', string='Mẫu Khảo Sát Áp Dụng',
        ondelete='set null')

    state = fields.Selection([
        ('draft', 'Nháp'),
        ('sent', 'Đã gửi chờ đánh giá'),
        ('completed', 'Đã hoàn tất đánh giá'),
        ('expired', 'Đã hết hạn'),
    ], string='Trạng thái', default='draft', required=True, tracking=True, index=True)

    csat_score = fields.Selection([
        ('1', '1 ⭐ - Rất thất vọng'),
        ('2', '2 ⭐ - Không hài lòng'),
        ('3', '3 ⭐ - Bình thường'),
        ('4', '4 ⭐ - Hài lòng'),
        ('5', '5 ⭐ - Rất hài lòng'),
    ], string='Điểm CSAT (1-5 Sao)', tracking=True)
    csat_score_int = fields.Integer(
        string='Điểm CSAT (Số)', compute='_compute_matrix_evaluation', store=True, aggregator='avg', group_operator='avg')
    csat_score_num = fields.Float(
        string='Điểm CSAT (Thực)', compute='_compute_matrix_evaluation', store=True, digits=(16, 2), aggregator='avg')

    nps_score = fields.Integer(
        string='Điểm NPS (0-10)', default=False, tracking=True, aggregator='avg', group_operator='avg',
        help='Thang điểm từ 0 (Chắc chắn không giới thiệu) đến 10 (Chắc chắn sẽ giới thiệu).')
    nps_category = fields.Selection([
        ('detractor', 'Detractor (0 - 6 điểm)'),
        ('passive', 'Passive (7 - 8 điểm)'),
        ('promoter', 'Promoter (9 - 10 điểm)'),
    ], string='Phân nhóm NPS', compute='_compute_matrix_evaluation', store=True)

    risk_level = fields.Selection([
        ('safe', 'Khách Thỏa Mãn Cốt Lõi (CSAT 4-5★ -> Không gọi làm phiền)'),
        ('neutral', 'Khách Trung Tính (CSAT 3★ & NPS 5-10)'),
        ('at_risk', 'Báo Động Nguy Cơ Cứu Vãn (CSAT 1-2★ hoặc CSAT 3★ + NPS 0-4)'),
    ], string='Đánh Giá Ma Trận Kép', compute='_compute_matrix_evaluation', store=True)

    customer_feedback = fields.Text(string='Ý kiến đóng góp của khách', tracking=True)
    sent_date = fields.Datetime(string='Thời điểm gửi khảo sát', readonly=True)
    completed_date = fields.Datetime(string='Thời điểm hoàn tất', readonly=True)
    survey_url = fields.Char(string='Link Web Khảo Sát', compute='_compute_survey_url')

    _token_uniq = models.Constraint(
        'unique(token)',
        'Token bảo mật của phiếu khảo sát phải là duy nhất!',
    )

    @api.depends('code', 'ticket_code', 'partner_name')
    def _compute_display_name(self):
        for rec in self:
            if rec.code and rec.code != 'New':
                suffix = rec.ticket_code or rec.partner_name or ''
                rec.display_name = f"[{rec.code}] {suffix}".strip()
            else:
                rec.display_name = rec.ticket_code or 'New'

    @api.depends('ticket_id', 'ticket_id.partner_id')
    def _compute_partner_id(self):
        for rec in self:
            if rec.ticket_id and rec.ticket_id.partner_id:
                rec.partner_id = rec.ticket_id.partner_id

    @api.depends('ticket_id', 'ticket_id.branch_id')
    def _compute_branch_id(self):
        for rec in self:
            if rec.ticket_id and rec.ticket_id.branch_id:
                rec.branch_id = rec.ticket_id.branch_id

    @api.depends('ticket_id', 'ticket_id.source')
    def _compute_source(self):
        for rec in self:
            if rec.ticket_id and rec.ticket_id.source:
                rec.source = rec.ticket_id.source

    @api.depends('ticket_id', 'ticket_id.partner_name', 'ticket_id.partner_id', 'ticket_id.email', 'ticket_id.phone', 'partner_id')
    def _compute_ticket_customer_info(self):
        for rec in self:
            t = rec.ticket_id
            if t:
                rec.partner_name = t.partner_name or (t.partner_id.name if t.partner_id else '')
                rec.email = t.email or (t.partner_id.email if t.partner_id else '')
                rec.phone = t.phone or (t.partner_id.phone if t.partner_id else '')
            elif rec.partner_id:
                if not rec.partner_name:
                    rec.partner_name = rec.partner_id.name or ''
                if not rec.email:
                    rec.email = rec.partner_id.email or ''
                if not rec.phone:
                    rec.phone = rec.partner_id.phone or ''

    def _compute_survey_url(self):
        base_url = self.env['ir.config_parameter'].sudo().get_param('web.base.url', 'http://localhost:8069')
        for rec in self:
            rec.survey_url = f"{base_url.rstrip('/')}/fnb/survey/{rec.token}" if rec.token else ''

    @api.depends('csat_score', 'nps_score', 'state')
    def _compute_matrix_evaluation(self):
        for rec in self:
            csat = int(rec.csat_score) if rec.csat_score and str(rec.csat_score).isdigit() else 0
            rec.csat_score_int = csat
            rec.csat_score_num = float(csat)
            nps = rec.nps_score if rec.nps_score is not False and rec.nps_score is not None else -1

            if nps < 0 or not rec.csat_score:
                rec.nps_category = False
                rec.risk_level = False
                continue

            if nps <= 6:
                rec.nps_category = 'detractor'
            elif nps <= 8:
                rec.nps_category = 'passive'
            else:
                rec.nps_category = 'promoter'

            # Ma trận kẹp đôi CSAT + NPS
            if csat >= 4:
                rec.risk_level = 'safe'
            elif csat <= 2 or (csat == 3 and nps <= 4):
                rec.risk_level = 'at_risk'
            else:
                rec.risk_level = 'neutral'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            code_val = vals.get('code')
            if not code_val or code_val == 'New' or code_val == self._preview_next_survey_code():
                vals['code'] = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.survey.response') or 'KS-00001'
            if not vals.get('token'):
                vals['token'] = self._generate_secure_token()
        return super().create(vals_list)

    def write(self, vals):
        all_protected_fields = {
            'ticket_id', 'partner_id', 'partner_name', 'email', 'phone',
            'branch_id', 'source', 'pos_order_id', 'template_id', 'state',
            'csat_score', 'nps_score', 'customer_feedback', 'sent_date', 'completed_date',
        }
        if not self.env.su and not self.env.context.get('bypass_survey_lock') and all_protected_fields.intersection(vals.keys()):
            raise exceptions.UserError(_("Phiếu khảo sát là chứng từ phản hồi do hệ thống ghi nhận tự động và không được phép chỉnh sửa trực tiếp."))

        score_fields = {'csat_score', 'nps_score', 'customer_feedback'}
        if not self.env.context.get('bypass_survey_lock') and any(f in vals for f in score_fields):
            for rec in self:
                if rec.state == 'completed':
                    raise exceptions.UserError(_("Không thể chỉnh sửa điểm số hoặc ý kiến phản hồi khi phiếu khảo sát đã hoàn tất đánh giá (ISS-D2-02)."))
        res = super().write(vals)
        if any(f in vals for f in ('state', 'csat_score', 'nps_score')):
            for rec in self:
                if rec.state == 'completed':
                    branch = rec.branch_id or (rec.ticket_id.branch_id if rec.ticket_id else False)
                    dt = rec.create_date.date() if rec.create_date else fields.Date.context_today(self)
                    self.env['crm.fnb.kpi.target'].sudo().refresh_kpi_for_event(
                        metrics=['csat_avg', 'nps'],
                        branch_ids=[branch.id] if branch else None,
                        dates=dt
                    )
        return res

    def action_submit_from_portal(self, csat_val, nps_val, feedback_text=''):
        """
        Xử lý ghi nhận kết quả chấm điểm từ cổng Web /fnb/survey/<token>.
        Chống Race-Condition / Submit kép (EC-05):
        - Khoá hàng trong DB bằng SELECT ... FOR UPDATE trước khi kiểm tra state.
        - Nếu state == 'completed', trả về False để Controller chỉ hiển thị trang cảm ơn,
          tuyệt đối không ghi đè điểm hoặc bắn lại thông báo.
        """
        self.ensure_one()
        if self.state == 'completed':
            return False
        self.env.flush_all()
        self.env.cr.execute(
            "SELECT state FROM crm_fnb_survey_response WHERE id = %s FOR UPDATE",
            [self.id]
        )
        row = self.env.cr.fetchone()
        if not row or row[0] == 'completed':
            return False

        try:
            csat_int = int(csat_val)
            nps_int = int(nps_val)
        except (TypeError, ValueError):
            raise exceptions.ValidationError(_("Điểm CSAT (1-5) và NPS (0-10) phải là số hợp lệ."))

        if csat_int not in (1, 2, 3, 4, 5):
            raise exceptions.ValidationError(_("Điểm CSAT phải nằm trong khoảng từ 1 đến 5 sao."))
        if not (0 <= nps_int <= 10):
            raise exceptions.ValidationError(_("Điểm NPS phải nằm trong khoảng từ 0 đến 10 điểm."))

        clean_feedback = (feedback_text or '').strip()
        now = fields.Datetime.now()

        self.sudo().write({
            'csat_score': str(csat_int),
            'nps_score': nps_int,
            'customer_feedback': clean_feedback,
            'state': 'completed',
            'completed_date': now,
        })

        # JIT Promotion Check: Thăng hạng nhanh nếu khách vừa có đơn POS đưa họ lên hạng
        partner_to_check = self.partner_id or (self.ticket_id.partner_id if self.ticket_id else False)
        if not partner_to_check and self.pos_order_id and self.pos_order_id.partner_id:
            partner_to_check = self.pos_order_id.partner_id
            if not self.partner_id:
                self.sudo().write({'partner_id': partner_to_check.id})

        if partner_to_check:
            try:
                partner_to_check.sudo()._check_and_promote_tier_if_eligible()
            except Exception as e:
                _logger.error("[Survey JIT Tier Check] Lỗi thăng hạng JIT cho khách %s: %s", partner_to_check.id, e)

        bot_user = self.env.ref('base.user_root', raise_if_not_found=False) or self.env.ref('base.user_admin', raise_if_not_found=False)
        ticket = self.ticket_id.sudo()
        if ticket:
            stage_closed = ticket._get_stage_by_role('closed')

            # GỌI ĐỘNG CƠ CỨU VÃN 1-ROUND & THUẬT TOÁN DS-CCRE (NGÀY 3)
            eval_res = ticket._evaluate_service_recovery(csat_int, nps_int, clean_feedback)

            ticket_vals = {
                'csat_score': ticket.csat_score if (ticket.source in ('qr_static', 'qr_dynamic') and ticket.csat_score) else str(csat_int),
                'nps_score': nps_int,
                'customer_feedback': clean_feedback,
                'closing_action_taken': 'survey_completed',
                'churn_risk_score': eval_res['churn_risk_score'],
                'risk_level': eval_res['risk_level'],
                'zone_code': eval_res['zone_code'],
                'is_vip_silent_care': eval_res['is_vip_silent_care'],
                'callback_status': ticket.callback_status if ticket.callback_status in ('recovered', 'failed') else eval_res['callback_status'],
                'is_recovery_needed': eval_res['is_recovery_needed'],
            }
            if stage_closed and ticket.stage_code == 'resolved':
                ticket_vals['stage_id'] = stage_closed.id
                ticket_vals['close_date'] = now

            # Issue L15: Bật cờ VIP Silent Care trên hồ sơ khách hàng nếu thuật toán DS-CCRE chỉ định
            if eval_res.get('is_vip_silent_care'):
                target_partner = ticket.partner_id or self.partner_id
                if target_partner:
                    target_partner.sudo().write({
                        'fnb_vip_silent_care': True,
                        'fnb_vip_silent_care_date': fields.Date.context_today(self),
                    })
                    target_partner.sudo().message_post(
                        body=Markup(_(
                            "⭐ <b>CHĂM SÓC NGẦM TẠI QUÁN (VIP SILENT CARE):</b><br/>"
                            "Khách VIP vừa đánh giá mức trung tính (CSAT %s★, NPS %sđ).<br/>"
                            "• <b>Chỉ thị:</b> Tuyệt đối KHÔNG gọi điện làm phiền.<br/>"
                            "• <b>Hành động:</b> Khi khách ghé quán lần tới, Quản lý chi nhánh chủ động ra bàn chào hỏi, cảm ơn và trân trọng mời món tráng miệng đặc biệt."
                        )) % (csat_int, nps_int),
                        subtype_xmlid='mail.mt_note'
                    )

            # Nếu kích hoạt cứu vãn -> phân bổ cuộc gọi cứu vãn fallback 3 tầng (áp dụng Courtesy Night Freeze)
            if eval_res.get('is_recovery_needed'):
                sla_hours = eval_res.get('sla_hours', 24)
                deadline = ticket._compute_courtesy_callback_deadline(now, sla_hours)

                # Phân bổ dự phòng 3 tầng:
                # 1. Quản lý chi nhánh
                # 2. CSKH giám sát
                # 3. OM / Quản trị viên
                assignee = False
                if ticket.branch_id and ticket.branch_id.manager_ids:
                    assignee = ticket.branch_id.manager_ids[0]
                elif ticket.cskh_id:
                    assignee = ticket.cskh_id
                else:
                    om_group = self.env.ref('crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
                    om_users = om_group.all_user_ids.filtered(lambda u: u.active) if om_group else self.env['res.users']
                    assignee = om_users[0] if om_users else (self.env.ref('base.user_admin', raise_if_not_found=False) or self.env.user)

                ticket_vals['callback_user_id'] = assignee.id if assignee else self.env.user.id
                ticket_vals['callback_deadline'] = deadline

                # Tạo mail.activity: Cuộc gọi nếu có SĐT, hoặc Email nếu chỉ có Email liên hệ
                t_phone = (ticket.phone or (ticket.partner_id.phone if ticket.partner_id else False) or '').strip()
                t_email = (ticket.email or (ticket.partner_id.email if ticket.partner_id else False) or '').strip()
                priority_badge = "🚨 [KHẨN CẤP 12H]" if sla_hours == 12 else "⚠️ [TIÊU CHUẨN 24H]"

                if t_phone:
                    call_type = self.env.ref('mail.mail_activity_data_call', raise_if_not_found=False)
                    if not call_type:
                        call_type = self.env['mail.activity.type'].sudo().search([('category', '=', 'phonecall')], limit=1)
                    if not call_type:
                        call_type = self.env['mail.activity.type'].sudo().search([], limit=1)
                    summary_text = f"{priority_badge} Cuộc gọi Chăm sóc Hòa giải - Khách hàng chưa hài lòng"
                elif t_email:
                    call_type = self.env.ref('mail.mail_activity_data_email', raise_if_not_found=False)
                    if not call_type:
                        call_type = self.env['mail.activity.type'].sudo().search([('category', '=', 'email')], limit=1)
                    if not call_type:
                        call_type = self.env['mail.activity.type'].sudo().search([], limit=1)
                    summary_text = f"{priority_badge} ✉️ [HÒA GIẢI EMAIL] Gửi email chăm sóc hòa giải khách hàng ({t_email})"
                else:
                    call_type = False
                    summary_text = False

                activity_deadline = fields.Datetime.context_timestamp(ticket, deadline).date()

                bot_user = self.env.ref('base.user_root', raise_if_not_found=False) or self.env.ref('base.user_admin', raise_if_not_found=False)
                act_model = self.env['mail.activity'].with_user(bot_user).with_context(
                    mail_activity_quick_update=True,
                    mail_auto_subscribe_no_notify=True,
                ) if bot_user else self.env['mail.activity'].sudo().with_context(
                    mail_activity_quick_update=True,
                    mail_auto_subscribe_no_notify=True,
                )
                if call_type and summary_text:
                    activity = act_model.create({
                        'res_id': ticket.id,
                        'res_model_id': self.env['ir.model']._get_id('crm.fnb.ticket'),
                        'activity_type_id': call_type.id,
                        'summary': summary_text,
                        'note': Markup("<p>%s</p>") % eval_res['recovery_reason'],
                        'user_id': assignee.id if assignee else self.env.user.id,
                        'date_deadline': activity_deadline,
                    })
                    ticket_vals['callback_activity_id'] = activity.id

            ticket.with_user(bot_user if bot_user else self.env.user).with_context(
                skip_closing_notification=True,
                mail_auto_subscribe_no_notify=True,
                mail_activity_quick_update=True,
            ).write(ticket_vals)

            stars_display = '⭐' * csat_int
            risk_badge = dict(self._fields['risk_level'].selection).get(self.risk_level, '')
            feedback_html = Markup("<br/>• <b>Ý kiến khách hàng:</b> <i>%s</i>") % clean_feedback if clean_feedback else Markup("")
            msg_body = Markup(
                "<div style='border-left: 4px solid #16a34a; padding-left: 12px;'>"
                "📊 <b>KHÁCH HÀNG ĐÃ HOÀN TẤT KHẢO SÁT [%s]</b><br/>"
                "• <b>Điểm CSAT:</b> %s (%s/5 sao)<br/>"
                "• <b>Điểm NPS:</b> %s/10 điểm (%s)<br/>"
                "• <b>Đánh giá Ma trận kép:</b> %s"
                "%s<br/>"
                "• <b>Đánh giá &amp; Hướng xử lý:</b> %s"
                "</div>"
            ) % (
                self.code,
                stars_display,
                csat_int,
                nps_int,
                self.nps_category or '',
                risk_badge,
                feedback_html,
                eval_res['recovery_reason'],
            )
            ticket_msg = ticket.with_user(bot_user if bot_user else self.env.user).with_context(
                mail_auto_subscribe_no_notify=True,
            )
            ticket_msg.message_post(body=msg_body, subtype_xmlid='mail.mt_note')
        else:
            # GỌI ĐỘNG CƠ CỨU VÃN DS-CCRE CHO KHẢO SÁT QR TRỰC TIẾP (CHƯA CÓ VÉ SỰ CỐ)
            # Issue L12: Lấy loại vé chuyên biệt cho QR (Zero Hardcode, có cơ chế JIT Seeding tự phục hồi)
            default_type = self.env['crm.fnb.ticket'].sudo()._get_or_create_qr_ticket_type()
            eval_res = self.env['crm.fnb.ticket'].sudo()._evaluate_service_recovery_standalone(
                csat_score=csat_int,
                nps_score=nps_int,
                customer_feedback=clean_feedback,
                partner=self.partner_id,
                ticket_type=default_type,
            )
            # Cập nhật kết quả ma trận & rủi ro lên phiếu khảo sát
            self.sudo().write({
                'risk_level': eval_res['risk_level'],
            })

            # Issue L15: Bật cờ VIP Silent Care trên hồ sơ khách hàng nếu khảo sát trực tiếp từ khách VIP
            if eval_res.get('is_vip_silent_care') and self.partner_id:
                self.partner_id.sudo().write({
                    'fnb_vip_silent_care': True,
                    'fnb_vip_silent_care_date': fields.Date.context_today(self),
                })
                self.partner_id.sudo().message_post(
                    body=Markup(_(
                        "⭐ <b>CHĂM SÓC NGẦM TẠI QUÁN (VIP SILENT CARE):</b><br/>"
                        "Khách VIP vừa đánh giá mức trung tính (CSAT %s★, NPS %sđ) qua khảo sát.<br/>"
                        "• <b>Chỉ thị:</b> Tuyệt đối KHÔNG gọi điện làm phiền.<br/>"
                        "• <b>Hành động:</b> Khi khách ghé quán lần tới, Quản lý chi nhánh chủ động ra bàn chào hỏi, cảm ơn và trân trọng mời món tráng miệng đặc biệt."
                    )) % (csat_int, nps_int),
                    subtype_xmlid='mail.mt_note'
                )
                self.sudo().message_post(
                    body=Markup(_(
                        "⭐ <b>KÍCH HOẠT VIP SILENT CARE:</b> Khách hàng VIP [%s] đánh giá trung tính (CSAT %s★, NPS %sđ). "
                        "Hệ thống đã bật cờ Chăm sóc Ngầm trên hồ sơ khách hàng thay vì gọi điện thoại làm phiền."
                    )) % (self.partner_id.name, csat_int, nps_int),
                    subtype_xmlid='mail.mt_note'
                )

            # KÍCH HOẠT TẠO VÉ SỰ CỐ KHẨN CẤP NẾU DS-CCRE YÊU CẦU CỨU VÃN
            contact_phone = (self.phone or (self.partner_id.phone if self.partner_id else False) or '').strip()
            contact_email = (self.email or (self.partner_id.email if self.partner_id else False) or '').strip()
            has_contact = bool(contact_phone or contact_email)

            if eval_res.get('is_recovery_needed'):
                if not has_contact:
                    # Issue L11: Khảo sát ẩn danh hoàn toàn (không SĐT, không Email)
                    # Ghi nhận đánh giá CSAT/NPS bình thường nhưng bỏ qua tạo Ticket và Cuộc gọi cứu vãn
                    # nhằm tránh làm rác danh sách sự cố và tránh task zombie gây trễ hạn SLA oan uổng
                    self.sudo().message_post(
                        body=Markup(
                            "<div style='border-left: 4px solid #f59e0b; padding-left: 10px; color: #b45309;'>"
                            "⚠️ <b>LƯU Ý CỨU VÃN (ẨN DANH):</b> Khách hàng đánh giá mức độ hài lòng thấp (%s★) "
                            "nhưng không để lại Số điện thoại hoặc Email liên hệ. "
                            "Hệ thống ghi nhận CSAT/NPS bình thường nhưng bỏ qua tạo Vé sự cố và Cuộc gọi cứu vãn "
                            "để tránh tạo công việc tồn đọng không thể liên lạc."
                            "</div>"
                        ) % csat_int,
                        subtype_xmlid='mail.mt_note'
                    )
                else:
                    source_label = dict(self._fields['source'].selection).get(self.source, 'QR')
                    branch_name = self.branch_id.name if self.branch_id else _('Nhà hàng F&B')
                    ticket_title = _("[%s] Đánh giá %s★ tại %s") % (source_label, csat_int, branch_name)

                    dish_items_html = ""
                    if self.pos_order_id and self.pos_order_id.lines:
                        items = "".join([f"<li>{l.product_id.display_name} (x{int(l.qty) if l.qty.is_integer() else l.qty})</li>" for l in self.pos_order_id.lines])
                        dish_items_html = f"<div style='margin-top:8px;'><b>Món ăn trong hóa đơn:</b><ul>{items}</ul></div>"

                    full_desc = (f"<p>{clean_feedback}</p>" if clean_feedback else "") + dish_items_html

                    sla_hours = eval_res.get('sla_hours', 24)
                    deadline = self.env['crm.fnb.ticket']._compute_courtesy_callback_deadline(now, sla_hours)

                    # Issue L12: Tính Mức độ ưu tiên động (Zero Hardcode, hoàn toàn theo biến số CRS, Zone, Tier)
                    dynamic_priority = self.env['crm.fnb.ticket'].sudo()._compute_dynamic_priority(
                        final_crs=eval_res['churn_risk_score'],
                        zone_code=eval_res['zone_code'],
                        sla_hours=sla_hours,
                        partner=self.partner_id,
                        ticket_type=default_type,
                    )

                    stage_new = self.env['crm.fnb.ticket']._get_stage_by_role('new')
                    ticket_vals = {
                        'name': ticket_title,
                        'stage_id': stage_new.id if stage_new else False,
                        'branch_id': self.branch_id.id if self.branch_id else False,
                        'source': self.source or 'qr_static',
                        'partner_id': self.partner_id.id if self.partner_id else False,
                        'partner_name': self.partner_name or (_('Khách quét mã QR') if not self.partner_id else False),
                        'phone': self.phone,
                        'email': self.email,
                        'ticket_type_id': default_type.id if default_type else False,
                        'priority': dynamic_priority,
                        'description': Markup(full_desc) if full_desc else False,
                        'csat_score': str(csat_int),
                        'nps_score': nps_int,
                        'customer_feedback': clean_feedback,
                        'churn_risk_score': eval_res['churn_risk_score'],
                        'risk_level': eval_res['risk_level'],
                        'zone_code': eval_res['zone_code'],
                        'is_vip_silent_care': eval_res['is_vip_silent_care'],
                        'callback_status': eval_res['callback_status'],
                        'is_recovery_needed': True,
                        'pos_order_id': self.pos_order_id.id if self.pos_order_id else False,
                        'pos_reference': (self.pos_order_id.pos_reference or self.pos_order_id.name) if self.pos_order_id else False,
                    }
                    from datetime import timedelta
                    initial_sla_deadline = now + timedelta(hours=default_type.sla_hours) if (default_type and default_type.sla_hours) else deadline
                    if deadline and deadline > initial_sla_deadline:
                        ticket_vals['sla_deadline'] = deadline

                    bot_user = self.env.ref('base.user_root', raise_if_not_found=False) or self.env.ref('base.user_admin', raise_if_not_found=False)
                    ticket_model = self.env['crm.fnb.ticket'].with_user(bot_user).with_context(
                        mail_auto_subscribe_no_notify=True,
                        mail_activity_quick_update=True,
                        skip_ticket_ack_activity=True,
                    ) if bot_user else self.env['crm.fnb.ticket'].sudo().with_context(
                        mail_auto_subscribe_no_notify=True,
                        mail_activity_quick_update=True,
                        skip_ticket_ack_activity=True,
                    )
                    new_ticket = ticket_model.create(ticket_vals)
                    self.sudo().write({'ticket_id': new_ticket.id})

                    sla_hours = eval_res.get('sla_hours', 24)
                    deadline = new_ticket._compute_courtesy_callback_deadline(now, sla_hours)

                    # Issue 1: Multi-BM Broadcast - Thu thập danh sách toàn bộ Quản lý chi nhánh đang hoạt động
                    target_managers = self.env['res.users']
                    if self.branch_id and self.branch_id.manager_ids:
                        target_managers = self.branch_id.manager_ids.filtered(lambda u: u.active)
                    if not target_managers:
                        if new_ticket.cskh_id:
                            target_managers = new_ticket.cskh_id
                        else:
                            om_group = self.env.ref('crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
                            om_users = om_group.all_user_ids.filtered(lambda u: u.active) if om_group else self.env['res.users']
                            target_managers = om_users[:1] if om_users else (self.env.ref('base.user_admin', raise_if_not_found=False) or self.env.user)

                    primary_assignee = target_managers[0] if target_managers else self.env.user

                    priority_badge = "🚨 [KHẨN CẤP 12H]" if sla_hours == 12 else "⚠️ [TIÊU CHUẨN 24H]"
                    pos_ref = (self.pos_order_id.pos_reference or self.pos_order_id.name) if self.pos_order_id else ""
                    bill_tag = f" - Mã Bill: {pos_ref}" if pos_ref else ""

                    # Issue 1: Hoạt động tích hợp 2-in-1 [TIẾP NHẬN & CỨU VÃN]
                    if contact_phone:
                        summary_text = f"{priority_badge} ⚡ [TIẾP NHẬN & CỨU VÃN]{bill_tag} - Khách đánh giá {csat_int}★"
                        act_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
                        if not act_type:
                            act_type = self.env.ref('mail.mail_activity_data_call', raise_if_not_found=False)
                    else:
                        summary_text = f"{priority_badge} ✉️ [TIẾP NHẬN & HÒA GIẢI EMAIL]{bill_tag} - Khách đánh giá {csat_int}★"
                        act_type = self.env.ref('mail.mail_activity_data_email', raise_if_not_found=False)

                    if not act_type:
                        act_type = self.env['mail.activity.type'].sudo().search([], limit=1)

                    # Gán deadline tuân thủ 100% Courtesy Night Freeze được cấu hình trong hệ thống
                    activity_deadline = fields.Datetime.context_timestamp(new_ticket, deadline).date()

                    # Trích xuất thông tin định danh & Món ăn thức uống (Không quản lý bàn)
                    contact_info = f"<b>Khách hàng:</b> {html.escape(new_ticket.partner_name or 'Khách quét QR')}"
                    if contact_phone:
                        contact_info += f" | <b>SĐT:</b> <a href='tel:{html.escape(contact_phone)}'>{html.escape(contact_phone)}</a>"
                    if contact_email:
                        contact_info += f" | <b>Email:</b> {html.escape(contact_email)}"

                    dish_info = ""
                    if self.pos_order_id and self.pos_order_id.lines:
                        items = ", ".join([f"{l.product_id.name} (x{int(l.qty) if l.qty.is_integer() else l.qty})" for l in self.pos_order_id.lines])
                        dish_info = f"<p style='margin:4px 0;'><b>Món đã gọi:</b> {html.escape(items)}</p>"

                    feedback_info = f"<p style='margin:4px 0;'><b>Ý kiến khách hàng:</b> <i>{html.escape(clean_feedback)}</i></p>" if clean_feedback else ""
                    action_guidance = f"<p style='margin:4px 0;'><b>Chỉ dẫn can thiệp:</b> {eval_res['recovery_reason']}</p>"
                    note_content = Markup(f"<div style='font-size:13px;'>{contact_info}{dish_info}{feedback_info}{action_guidance}</div>")

                    act_model = self.env['mail.activity'].with_user(bot_user).with_context(
                        mail_activity_quick_update=True,
                        mail_auto_subscribe_no_notify=True,
                        skip_fnb_call_limit=True,
                    ) if bot_user else self.env['mail.activity'].sudo().with_context(
                        mail_activity_quick_update=True,
                        mail_auto_subscribe_no_notify=True,
                        skip_fnb_call_limit=True,
                    )

                    # Broadcast To-Do 2-in-1 cho toàn bộ Quản lý chi nhánh
                    first_act_id = False
                    for mgr in target_managers:
                        act = act_model.create({
                            'res_id': new_ticket.id,
                            'res_model_id': self.env['ir.model']._get_id('crm.fnb.ticket'),
                            'activity_type_id': act_type.id if act_type else False,
                            'summary': summary_text,
                            'note': note_content,
                            'user_id': mgr.id,
                            'date_deadline': activity_deadline,
                        })
                        if not first_act_id:
                            first_act_id = act.id

                    # Thêm các Quản lý vào Followers của vé để nhận đầy đủ cập nhật Chatter
                    new_ticket.message_subscribe(target_managers.mapped('partner_id').ids)

                    new_ticket.sudo().write({
                        'user_id': primary_assignee.id,
                        'callback_user_id': primary_assignee.id,
                        'callback_deadline': deadline,
                        'callback_activity_id': first_act_id,
                    })

                    stars_display = '⭐' * csat_int
                    msg_body = Markup(
                        "<div style='border-left: 4px solid #ef4444; padding-left: 12px;'>"
                        "🚨 <b>TỰ ĐỘNG KHỞI TẠO TICKET TỪ MÃ %s [%s]</b><br/>"
                        "• <b>Điểm CSAT:</b> %s (%s/5 sao)<br/>"
                        "• <b>Điểm NPS:</b> %s/10 điểm (%s)<br/>"
                        "• <b>Điểm CRS (Nguy cơ rời bỏ):</b> %s/100<br/>"
                        "• <b>Ý kiến khách hàng:</b> <i>%s</i><br/>"
                        "• <b>Chỉ dẫn cứu vãn:</b> %s"
                        "</div>"
                    ) % (
                        source_label.upper(),
                        self.code,
                        stars_display,
                        csat_int,
                        nps_int,
                        self.nps_category or '',
                        eval_res['churn_risk_score'],
                        clean_feedback or _('(Không có lời nhắn)'),
                        eval_res['recovery_reason'],
                    )
                    new_ticket_msg = new_ticket.with_user(bot_user).with_context(
                        mail_auto_subscribe_no_notify=True,
                    ) if bot_user else new_ticket.sudo().with_context(
                        mail_auto_subscribe_no_notify=True,
                    )
                    new_ticket_msg.message_post(body=msg_body, subtype_xmlid='mail.mt_note')

        # Cập nhật kết quả lên Hóa đơn POS liên kết (Chính sách 1 Bill - 1 Review)
        if self.pos_order_id:
            pos_vals = {
                'fnb_feedback_submitted': True,
                'fnb_survey_id': self.id,
            }
            if self.ticket_id:
                pos_vals['fnb_ticket_id'] = self.ticket_id.id
            self.pos_order_id.sudo().write(pos_vals)

        # Kích hoạt tính toán lại KPI CSAT và NPS theo thời gian thực (Real-time Sync)
        branch = self.branch_id or (self.ticket_id.branch_id if self.ticket_id else False)
        self.env['crm.fnb.kpi.target'].sudo().refresh_kpi_for_event(
            metrics=['csat_avg', 'nps'],
            branch_ids=[branch.id] if branch else None,
            dates=fields.Date.context_today(self)
        )

        return True

    def action_open_ticket(self):
        """Mở trực tiếp phiếu ticket sự cố tương ứng."""
        self.ensure_one()
        if not self.ticket_id:
            raise exceptions.UserError(_("Phiếu khảo sát này chưa liên kết với Ticket sự cố nào."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Phiếu Ticket Sự Cố: %s") % (self.ticket_id.code or self.ticket_id.name),
            'res_model': 'crm.fnb.ticket',
            'res_id': self.ticket_id.id,
            'view_mode': 'form',
            'target': 'current',
        }

    # =========================================================================
    # THU PHỄU HỘI VIÊN & ĐỐI SOÁT KHÁCH HÀNG F&B (CUSTOMER ACQUISITION)
    # =========================================================================
    @api.model
    def _sanitize_vietnamese_phone(self, phone):
        """Làm sạch và kiểm tra số điện thoại di động Việt Nam hợp lệ (10 số)."""
        if not phone:
            return None
        import re
        clean = re.sub(r'[\s\-\.\+]+', '', str(phone).strip())
        if clean.startswith('84'):
            clean = '0' + clean[2:]
        # Regex VN phone: 10 chữ số bắt đầu bằng 03, 05, 07, 08, 09
        if re.match(r'^0(?:3|5|7|8|9)\d{8}$', clean):
            blacklist = {'0123456789', '0987654321', '0000000000', '0111111111', '0999999999', '0888888888'}
            if clean not in blacklist:
                return clean
        return None

    @api.model
    def _sanitize_email(self, email):
        """Làm sạch và kiểm tra email hợp lệ."""
        if not email:
            return None
        import re
        clean = str(email).strip().lower()
        if re.match(r'^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$', clean):
            return clean
        return None

    @api.model
    def _find_or_create_fnb_partner(self, name=None, phone=None, email=None, branch=None, source='qr_static'):
        """
        Tìm kiếm đối soát hoặc tự động khởi tạo hồ sơ Khách hàng F&B (res.partner):
        - Ưu tiên 1: Dò tìm theo Số điện thoại đã chuẩn hóa.
        - Ưu tiên 2: Dò tìm theo Email hợp lệ.
        - Nếu chưa có: Tạo mới hồ sơ res.partner với is_fnb_customer=True, cấp mã KH-00xxx,
          gán chi nhánh, nguồn thu hút fnb_acquisition_source, và ghi log Chatter.
        """
        import re
        clean_phone = self._sanitize_vietnamese_phone(phone)
        clean_email = self._sanitize_email(email)
        Partner = self.env['res.partner'].sudo()

        matched_partner = False

        # 1. Tìm theo SĐT
        if clean_phone:
            candidates = Partner.search([('phone', '!=', False)])
            for p in candidates:
                p_digits = re.sub(r'[\s\-\.\+]+', '', p.phone or '')
                if p_digits.startswith('84'):
                    p_digits = '0' + p_digits[2:]
                if p_digits == clean_phone:
                    matched_partner = p
                    break

        # 2. Tìm theo Email nếu chưa tìm thấy qua SĐT
        if not matched_partner and clean_email:
            matched_partner = Partner.search([('email', '=ilike', clean_email)], limit=1)

        # Nếu đã tìm thấy khách cũ: Cập nhật bổ sung thông tin thiếu
        if matched_partner:
            vals_to_update = {}
            if not matched_partner.is_fnb_customer:
                vals_to_update['is_fnb_customer'] = True
            if not matched_partner.fnb_branch_id and branch:
                vals_to_update['fnb_branch_id'] = branch.id
            if clean_email and not matched_partner.email:
                vals_to_update['email'] = clean_email
            if clean_phone and not matched_partner.phone:
                vals_to_update['phone'] = clean_phone
            if vals_to_update:
                matched_partner.write(vals_to_update)
            return matched_partner

        # 3. Nếu chưa có và thông tin không đủ hợp lệ -> Không tạo khách rác
        if not clean_phone and not clean_email:
            return False

        # 4. Chuẩn hóa tên khách hàng lịch sự
        clean_name = (name or '').strip()
        if not clean_name or len(clean_name) < 2:
            if clean_phone:
                clean_name = f"Khách hàng ({clean_phone[:3]}***{clean_phone[-3:]})"
            else:
                clean_name = f"Khách hàng ({clean_email.split('@')[0]})"

        partner_vals = {
            'name': clean_name,
            'phone': clean_phone or (phone.strip() if phone else False),
            'email': clean_email or (email.strip() if email else False),
            'is_fnb_customer': True,
            'fnb_branch_id': branch.id if branch else False,
            'fnb_acquisition_source': source or 'manual',
        }
        new_partner = Partner.create(partner_vals)

        # Ghi log Chatter trên hồ sơ khách hàng mới
        source_label = dict(self._fields['source'].selection).get(source, source or 'Khảo sát')
        branch_name = branch.name if branch else _('Hệ thống')
        chatter_msg = Markup(
            "<div style='border-left: 4px solid #10b981; padding-left: 10px;'>"
            "🎉 <b>KHÁCH HÀNG F&B MỚI (TỰ ĐỘNG THU PHỄU)</b><br/>"
            "• <b>Mã KH:</b> %s<br/>"
            "• <b>Kênh thu hút:</b> %s<br/>"
            "• <b>Chi nhánh tiếp nhận:</b> %s"
            "</div>"
        ) % (new_partner.fnb_customer_code or 'N/A', source_label, branch_name)
        new_partner.message_post(body=chatter_msg, subtype_xmlid='mail.mt_note')

        return new_partner

    def action_create_fnb_partner(self):
        """Tạo hồ sơ khách hàng lẻ cho 1 phiếu khảo sát."""
        self.ensure_one()
        if self.partner_id:
            raise exceptions.UserError(_("Phiếu khảo sát này đã được liên kết với khách hàng %s!") % self.partner_id.name)
        if not self.phone and not self.email:
            raise exceptions.UserError(_("Phiếu khảo sát này không có Số điện thoại hoặc Email để tạo hồ sơ khách hàng!"))

        partner = self._find_or_create_fnb_partner(
            name=self.partner_name,
            phone=self.phone,
            email=self.email,
            branch=self.branch_id,
            source=self.source,
        )
        if not partner:
            raise exceptions.UserError(_("Số điện thoại hoặc Email không hợp lệ (không đáp ứng tiêu chuẩn định dạng)."))

        self.sudo().write({'partner_id': partner.id})
        if self.ticket_id and not self.ticket_id.partner_id:
            self.ticket_id.sudo().write({'partner_id': partner.id})

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Đã Tạo Khách Hàng F&B!'),
                'message': _('Đã tạo thành công khách hàng [%s] %s và liên kết với phiếu khảo sát.') % (partner.fnb_customer_code or '', partner.name),
                'type': 'success',
                'sticky': False,
            }
        }

    def action_bulk_create_fnb_partners(self):
        """Hành động hàng loạt: Chuyển đổi các phiếu khảo sát chưa có hồ sơ thành Khách hàng F&B."""
        unlinked_surveys = self.filtered(lambda s: not s.partner_id and (s.phone or s.email))
        if not unlinked_surveys:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'title': _('Không Có Dữ Liệu Phù Hợp'),
                    'message': _('Không có phiếu khảo sát nào có thông tin liên hệ (SĐT/Email) chưa được liên kết khách hàng trong danh sách chọn.'),
                    'type': 'warning',
                    'sticky': False,
                }
            }

        created_count = 0
        matched_count = 0
        for survey in unlinked_surveys:
            old_partner_count = self.env['res.partner'].sudo().search_count([('phone', '!=', False)])
            partner = self._find_or_create_fnb_partner(
                name=survey.partner_name,
                phone=survey.phone,
                email=survey.email,
                branch=survey.branch_id,
                source=survey.source,
            )
            if partner:
                survey.sudo().write({'partner_id': partner.id})
                if survey.ticket_id and not survey.ticket_id.partner_id:
                    survey.ticket_id.sudo().write({'partner_id': partner.id})
                new_partner_count = self.env['res.partner'].sudo().search_count([('phone', '!=', False)])
                if new_partner_count > old_partner_count:
                    created_count += 1
                else:
                    matched_count += 1

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Chuyển Đổi Khách Hàng F&B Hoàn Tất!'),
                'message': _('Đã xử lý %s phiếu: Tạo mới %s khách hàng, đối soát khớp %s khách hàng cũ.') % (
                    len(unlinked_surveys), created_count, matched_count
                ),
                'type': 'success',
                'sticky': False,
            }
        }
