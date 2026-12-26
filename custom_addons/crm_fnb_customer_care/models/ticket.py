import base64
import html
import json
import logging
import math
import pytz
import re
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta
from markupsafe import Markup
from odoo import api, fields, models, _, exceptions  # type: ignore[import-not-found]
from odoo.tools.misc import file_open
from .ticket_type import GENERAL_RESOLUTION_KEYWORDS

_logger = logging.getLogger(__name__)

_SPAM_BLACKLIST_SUBSTRINGS = (
    'asdf', 'qwer', 'zxcv', 'hjkl', 'abcd', 'test', 'spam', 'xxxx', 'blah', '1234', '0000',
)
_SPAM_BLACKLIST_WORDS = {
    'ok', 'oke', 'okay', 'done', 'xong', 'test', 'testing', 'asdf', 'qwer', 'zxcv',
    'abc', 'abcd', 'xyz', 'none', 'null', 'na', 'khong', 'ko', 'k', 'okie', 'yes', 'no',
}


class CRMFNBTicket(models.Model):
    _name = 'crm.fnb.ticket'
    _description = 'F&B Customer Care Ticket'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'create_date desc, id desc'
    _rec_names_search = ['code', 'name', 'phone', 'partner_name']

    code = fields.Char(
        string='Mã Vé', readonly=True, copy=False, index=True, tracking=True,
        help='Mã định danh tự động của vé sự cố (Vd: TK-00001).'
    )
    name = fields.Char(string='Tiêu đề Vé', required=True, copy=False, default='Mới',
                       tracking=True, help='Tóm tắt ngắn gọn nội dung khiếu nại hoặc yêu cầu.')
    description = fields.Html(string='Mô tả',
                              help='Nội dung chi tiết của khiếu nại/yêu cầu từ khách hàng.')
    internal_notes = fields.Html(string='Ghi chú Nội bộ',
                                 help='Ghi chú dành riêng cho nhân viên xử lý, khách hàng không nhìn thấy phần này.')

    source = fields.Selection([
        ('qr_static', 'QR tĩnh'),
        ('qr_dynamic', 'QR động'),
        ('pos', 'POS'),
        ('call_center', 'Tổng đài'),
        ('email', 'Email'),
        ('delivery', 'Giao hàng / App Delivery'),
        ('booking', 'Đặt bàn / Hotline'),
        ('other', 'Khác')
    ], string='Nguồn', default='call_center', tracking=True, help='Kênh tiếp nhận khiếu nại này.')

    branch_id = fields.Many2one('fnb.branch', string='Chi nhánh',
                                tracking=True, help='Chi nhánh F&B phát sinh sự việc.')
    allowed_user_ids = fields.Many2many(
        'res.users', compute='_compute_allowed_user_ids')
    ticket_type_id = fields.Many2one('crm.fnb.ticket.type', string='Loại Vé', tracking=True,
                                     help='Phân loại khiếu nại để tự động tính thời gian xử lý (SLA).')
    partner_id = fields.Many2one('res.partner', string='Khách hàng',
                                 tracking=True, help='Khách hàng liên quan đến vé khiếu nại này.')
    fnb_customer_code = fields.Char(
        related='partner_id.fnb_customer_code', string='Mã Khách hàng', readonly=True)
    user_id = fields.Many2one('res.users', string='Người xử lý (Assignee)',
                              tracking=True, help='Nhân viên chịu trách nhiệm xử lý trực tiếp vé này.')
    cskh_id = fields.Many2one('res.users', string="CSKH Giám sát",
                              help='Nhân viên CSKH theo dõi tiến độ xử lý của vé.')

    partner_name = fields.Char(string='Tên khách (Vãng lai)', tracking=True,
                               help='Tên khách hàng xưng hô (dành cho khách vãng lai hoặc tự động điền từ khách thành viên).')
    phone = fields.Char(string='Số điện thoại', tracking=True,
                        help='Số điện thoại liên hệ của khách hàng.')
    email = fields.Char(string='Email', tracking=True,
                        help='Địa chỉ email liên hệ của khách hàng.')
    pos_reference = fields.Char(string='Mã bill POS', tracking=True,
                                help='Mã số hóa đơn in trên bill nếu khách vãng lai còn giữ (tùy chọn).')
    pos_order_id = fields.Many2one('pos.order', string='Đơn hàng POS', tracking=True,
                                   help='Liên kết trực tiếp tới đơn hàng POS phát sinh sự cố hoặc đánh giá.')
    is_walk_in_customer = fields.Boolean(
        string='Khách vãng lai', compute='_compute_is_walk_in_customer', store=True,
        help='Đánh dấu vé của khách vãng lai (chưa có hồ sơ thành viên).')
    fnb_customer_segment = fields.Many2one(
        'crm.fnb.customer.tier', related='partner_id.fnb_customer_segment', string='Hạng Khách hàng', readonly=True)
    tier_ribbon_theme = fields.Selection(
        related='partner_id.tier_ribbon_theme', string='Màu Ribbon Hạng', readonly=True)

    stage_id = fields.Many2one('crm.fnb.ticket.stage', string='Giai đoạn', tracking=True,
                               group_expand='_read_group_stage_ids', default=lambda self: self._default_stage_id(), help='Tiến độ hiện tại của vé.')
    priority = fields.Selection([
        ('0', 'Thấp'),
        ('1', 'Bình thường'),
        ('2', 'Cao'),
        ('3', 'Khẩn cấp')
    ], string='Mức độ Ưu tiên', default='1', tracking=True, help='Độ khẩn cấp của vé. Tự động chuyển Khẩn cấp nếu là khách VIP.')

    close_date = fields.Datetime(string='Ngày Đóng', readonly=True,
                                 tracking=True, help='Thời điểm vé được chuyển sang giai đoạn Đóng.')
    sla_deadline = fields.Datetime(string='Hạn chót SLA', compute='_compute_sla_deadline', store=True,
                                   tracking=True, help='Hạn chót phải xử lý xong khiếu nại dựa trên thời gian SLA quy định.')

    active = fields.Boolean(string='Hoạt động', default=True, tracking=True)
    is_archive_requested = fields.Boolean(
        string='Đã Yêu cầu Lưu trữ', default=False, tracking=True)

    # TRƯỜNG MỚI: Nhận diện quyền Quản lý/Admin ngay trên giao diện
    is_current_user_om = fields.Boolean(
        compute='_compute_is_current_user_om', string='Là Quản lý (OM)')
    # TRƯỜNG MỚI: Check real-time xem ticket có đang dính phiếu Nháp hoặc Chờ duyệt không
    has_pending_archive = fields.Boolean(
        compute='_compute_has_pending_archive', string='Có Yêu cầu chờ Duyệt')

    is_current_user_pos = fields.Boolean(
        compute='_compute_is_current_user_pos', string='Là User POS')

    # ===== PHASE 1 - NGÀY 1: KỶ LUẬT GIAI ĐOẠN, MTTA & CHỐNG BÁO ĐỘNG GIẢ =====
    acknowledge_date = fields.Datetime(
        string='Thời điểm Tiếp nhận', readonly=True, copy=False, tracking=True,
        help='Thời điểm người xử lý chính thức tiếp nhận (bấm nút hoặc kéo vé sang Đang xử lý).')
    mtta_minutes = fields.Float(
        string='MTTA (Phút)', compute='_compute_mtta_minutes', store=True, digits=(16, 1),
        aggregator='avg',
        help='Mean Time To Acknowledge: số phút từ lúc tạo vé đến lúc tiếp nhận xử lý.')
    mttr_hours = fields.Float(
        string='MTTR (Giờ)', compute='_compute_sla_metrics', store=True, digits=(16, 1),
        aggregator='avg',
        help='Mean Time To Resolve: số giờ từ lúc tạo vé đến lúc đóng/giải quyết xong.')
    sla_status = fields.Selection([
        ('exempt', 'Không áp dụng SLA'),
        ('late', 'Quá hạn SLA'),
        ('on_time', 'Đúng hạn SLA'),
    ], string='Trạng thái SLA', compute='_compute_sla_metrics', store=True, index=True,
        help='Đánh giá tuân thủ cam kết SLA của vé.')
    resolved_date = fields.Datetime(
        string='Thời điểm Giải quyết', readonly=True, copy=False, tracking=True,
        help='Thời điểm cơ sở hoàn tất xử lý sự cố cho khách hàng.')
    resolution_notes = fields.Text(
        string='Phương án Xử lý', tracking=True, copy=False,
        help='Tóm tắt giải pháp thực tế đã xử lý cho khách (bắt buộc khi chuyển sang Đã giải quyết / Đóng).')
    resolution_chips_payload = fields.Text(
        string='Dữ liệu Chọn nhanh Phương án (JSON)', copy=False,
        help='Lưu trạng thái JSON của các nút phương án xử lý đã chọn và ghi chú mục Khác.')
    available_resolution_keywords = fields.Text(
        string='Từ khóa Phương án Gợi ý (JSON)',
        compute='_compute_available_resolution_keywords', store=False,
        help='Danh sách phương án xử lý gợi ý dạng JSON theo Loại Vé hiện tại (fallback về bộ tổng nếu loại vé chưa cấu hình).')
    stage_code = fields.Selection([
        ('new', 'Mới'),
        ('in_progress', 'Đang xử lý'),
        ('resolved', 'Đã giải quyết'),
        ('closed', 'Đã đóng'),
        ('other', 'Khác'),
    ], string='Vai trò Giai đoạn', compute='_compute_stage_code',
        help='Vai trò nghiệp vụ của giai đoạn hiện tại (dùng cho hiển thị nút và ràng buộc).')
    grace_call_deadline = fields.Date(
        string='Hạn chót lịch hẹn khách', readonly=True, copy=False, tracking=True,
        help='Mốc ngày hẹn gọi khách đầu tiên được hệ thống khóa (tối đa 1 lần, không quá +1 ngày) '
             'để tạm hoãn leo thang OM. Không cho phép dời lịch hẹn liên tục để né SLA.')
    has_scheduled_call = fields.Boolean(
        string='Có lịch hẹn khách', compute='_compute_has_scheduled_call',
        help='Vé đang có lịch hẹn cuộc gọi còn hiệu lực với khách hàng.')
    is_escalated_to_om = fields.Boolean(
        string='Đã leo thang lên OM', default=False, copy=False, readonly=True,
        help='Đánh dấu vé đã được bắn cảnh báo quá hạn SLA lên Giám đốc Vận hành (chống bắn lặp).')

    # ===== PHASE 1 - NGÀY 2: ĐA LUỒNG ĐÓNG VÉ, KHẢO SÁT (KS-xxxxx) & WEB PORTAL =====
    survey_response_ids = fields.One2many(
        'crm.fnb.survey.response', 'ticket_id', string='Phiếu Khảo Sát Hài Lòng')
    survey_count = fields.Integer(
        string='Số phiếu khảo sát', compute='_compute_survey_info')
    latest_survey_id = fields.Many2one(
        'crm.fnb.survey.response', string='Phiếu Khảo Sát Gần Nhất',
        compute='_compute_survey_info')
    survey_code = fields.Char(
        string='Mã Khảo Sát', compute='_compute_survey_info')
    survey_token = fields.Char(
        string='Token Khảo Sát', compute='_compute_survey_info')
    survey_url = fields.Char(
        string='Link Web Khảo Sát', compute='_compute_survey_info')
    survey_state = fields.Selection([
        ('draft', 'Nháp'),
        ('sent', 'Đã gửi chờ đánh giá'),
        ('completed', 'Đã hoàn tất đánh giá'),
        ('expired', 'Đã hết hạn'),
    ], string='Trạng thái Khảo sát', compute='_compute_survey_info')
    csat_score = fields.Selection([
        ('1', '1 ⭐ - Rất thất vọng'),
        ('2', '2 ⭐ - Không hài lòng'),
        ('3', '3 ⭐ - Bình thường'),
        ('4', '4 ⭐ - Hài lòng'),
        ('5', '5 ⭐ - Rất hài lòng'),
    ], string='Điểm CSAT (1-5 Sao)', tracking=True, readonly=True, copy=False)
    nps_score = fields.Integer(
        string='Điểm NPS (0-10)', default=False, tracking=True, readonly=True, copy=False)
    customer_feedback = fields.Text(
        string='Ý kiến phản hồi của khách', readonly=True, copy=False)
    closing_action_taken = fields.Selection([
        ('survey_sent', 'Đã gửi Email Khảo sát (Chờ khách chấm điểm)'),
        ('survey_completed', 'Khách đã đánh giá -> Hoàn tất đóng phiếu (Closed)'),
        ('survey_expired', 'Khảo sát quá hạn 3 ngày -> Tự động đóng (Closed)'),
        ('no_email_auto_closed', 'Khách không có Email -> Tự động Đóng (Closed)'),
        ('rate_limited_auto_closed', 'Chống Spam 3 ngày -> Tự động Đóng (Closed)'),
        ('thank_you_sent', 'Đã gửi Thư Cảm Ơn Tri Ân -> Tự động Đóng (Closed)'),
        ('direct_closed', 'Sự vụ nội bộ -> Đóng trực tiếp (Closed)'),
    ], string='Kết quả Luồng Đóng Vé', readonly=True, copy=False, tracking=True)

    # ===== PHASE 1 - NGÀY 3 & 4: ĐỘNG CƠ CỨU VÃN 1-ROUND, DS-CCRE & COURTESY NIGHT FREEZE =====
    churn_risk_score = fields.Float(
        string='Tỷ lệ Nguy cơ Rời bỏ (CRS)', digits=(4, 1), readonly=True, copy=False, tracking=True,
        aggregator='avg',
        help='Chỉ số tính từ thuật toán DS-CCRE (0.0 - 100.0) lượng hóa nguy cơ khách rời bỏ thương hiệu.')
    risk_level = fields.Selection([
        ('safe', 'Khách thỏa mãn (Safe)'),
        ('neutral', 'Khách trung tính (Neutral)'),
        ('at_risk', 'Báo động nguy cơ (At-Risk)'),
    ], string='Mức độ rủi ro', default='safe', readonly=True, copy=False, tracking=True)
    zone_code = fields.Selection([
        ('ZONE_SAFE', 'Vùng an toàn (ZONE_SAFE)'),
        ('ZONE_WARNING', 'Vùng cảnh báo (ZONE_WARNING)'),
        ('ZONE_CRITICAL', 'Vùng khẩn cấp (ZONE_CRITICAL)'),
        ('ZONE_NEUTRAL', 'Vùng trung tính (ZONE_NEUTRAL)'),
    ], string='Phân vùng Tọa độ 2D', readonly=True, copy=False)
    is_vip_silent_care = fields.Boolean(
        string='Chăm sóc ngầm khách VIP', default=False, readonly=True, copy=False, tracking=True,
        help='Cờ nội bộ bật khi khách VIP chấm điểm trung tính (CSAT 3★, NPS 5-6đ). '
             'Tuyệt đối không gọi điện thoại làm phiền; Quản lý sẽ trực tiếp đón tiếp và tặng món lần ghé sau.')
    callback_status = fields.Selection([
        ('none', 'Không cần gọi'),
        ('pending', 'Chờ gọi cứu vãn'),
        ('recovered', 'Cứu vãn thành công'),
        ('failed', 'Khách từ chối giải pháp'),
        ('unreachable', 'Không liên lạc được'),
        ('archived', 'Đã hủy / Lưu trữ'),
    ], string='Trạng thái Cứu vãn', default='none', readonly=True, copy=False, tracking=True)
    is_recovery_needed = fields.Boolean(
        string='Cần cứu vãn', default=False, readonly=True, copy=False)
    callback_user_id = fields.Many2one(
        'res.users', string='Người phụ trách Cuộc gọi', readonly=True, copy=False, tracking=True)
    callback_deadline = fields.Datetime(
        string='Hạn chót gọi cứu vãn', readonly=True, copy=False)
    callback_notes = fields.Text(
        string='Ghi chú Cuộc gọi Cứu vãn', readonly=True, copy=False)
    callback_activity_id = fields.Many2one(
        'mail.activity', string='Hoạt động Cuộc gọi', readonly=True, copy=False)
    callback_attempt_count = fields.Integer(
        string='Số lần gọi cứu vãn', default=0, readonly=True, copy=False, tracking=True,
        help='Đếm số lần liên hệ cứu vãn khách hàng (Quy tắc 2-Touch: Tối đa 2 lần gọi, cho phép hẹn gọi lại 1 lần duy nhất sau 4 tiếng).'
    )

    # ---------- Chuẩn hóa Mã tự sinh & Múi giờ Việt Nam ----------
    @api.model
    def _preview_next_ticket_code(self):
        seq = self.env['ir.sequence'].sudo().search([('code', '=', 'crm.fnb.ticket')], limit=1)
        if seq:
            return seq.get_next_char(seq.number_next_actual)
        return 'TK-00001'

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'code' in fields_list and not res.get('code'):
            res['code'] = self._preview_next_ticket_code()
        return res

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            if rec.code and rec.name:
                rec.display_name = f"[{rec.code}] {rec.name}"
            else:
                rec.display_name = rec.name or rec.code or ''

    @api.model
    def _get_vn_today(self):
        """Luôn lấy ngày hiện tại theo múi giờ chuẩn Việt Nam (Asia/Saigon, UTC+7),
        đảm bảo đồng bộ 100% giữa giao diện người dùng và khi chạy ir.cron (OdooBot)."""
        tz_name = self.env.context.get('tz') or self.env.user.tz or 'Asia/Saigon'
        return fields.Date.context_today(self.with_context(tz=tz_name))

    @api.model
    def _backfill_all_fnb_sequences(self):
        """Cấp mã tự sinh bù (Backfill) cho toàn bộ dữ liệu cũ chưa có mã khi nâng cấp module,
        đồng thời đồng bộ múi giờ Asia/Saigon cho OdooBot."""
        IrSeq = self.env['ir.sequence'].sudo()

        # 0. Đồng bộ múi giờ Asia/Saigon cho OdooBot (base.user_root)
        root_user = self.env.ref('base.user_root', raise_if_not_found=False)
        if root_user and root_user.partner_id and root_user.partner_id.tz != 'Asia/Saigon':
            root_user.partner_id.sudo().write({'tz': 'Asia/Saigon'})

        # 1. Backfill Mã Vé (TK-00001)
        tickets_no_code = self.sudo().with_context(active_test=False).search(
            [('code', '=', False)], order='id asc'
        )
        for ticket in tickets_no_code:
            code = IrSeq.next_by_code('crm.fnb.ticket') or f"TK-{ticket.id:05d}"
            super(CRMFNBTicket, ticket).write({'code': code})

        # 2. Backfill grace_call_deadline cho các vé đã có lịch hẹn Call trước đó
        all_tickets = self.sudo().with_context(active_test=False).search([('grace_call_deadline', '=', False)])
        for ticket in all_tickets:
            call_acts = ticket.activity_ids.filtered(
                lambda a: a.date_deadline and (
                    a.activity_type_id.category == 'phonecall'
                    or 'hẹn' in (a.summary or '').lower()
                )
            )
            if call_acts:
                earliest = min(call_acts.mapped('date_deadline'))
                super(CRMFNBTicket, ticket).write({'grace_call_deadline': earliest})

        # 3. Backfill Mã Khách hàng F&B (KH-00001)
        Partner = self.env['res.partner'].sudo().with_context(active_test=False)
        fnb_partners = Partner.search([
            ('is_fnb_customer', '=', True),
            ('fnb_customer_code', '=', False),
        ], order='id asc')
        for partner in fnb_partners:
            if partner.user_ids and any(not u.share for u in partner.user_ids):
                continue
            code = IrSeq.next_by_code('crm.fnb.customer') or f"KH-{partner.id:05d}"
            super(models.Model, partner).write({'fnb_customer_code': code})

        # 4. Backfill Mã Phiếu Yêu cầu Lưu trữ (AR-00001)
        ArchiveReq = self.env['crm.fnb.archive.request'].sudo()
        reqs = ArchiveReq.search([], order='id asc')
        for req in reqs:
            if not req.name or not req.name.startswith('AR-'):
                code = IrSeq.next_by_code('crm.fnb.archive.request') or f"AR-{req.id:05d}"
                super(models.Model, req).write({'name': code})

        # 5. Backfill Mã Chi nhánh (CN-001) nếu đang trống
        Branch = self.env['fnb.branch'].sudo().with_context(active_test=False)
        branches_no_code = Branch.search([('code', '=', False)], order='id asc')
        for branch in branches_no_code:
            code = IrSeq.next_by_code('fnb.branch') or f"CN-{branch.id:03d}"
            super(models.Model, branch).write({'code': code})

        # 6. Chuẩn hóa web.base.url.freeze & Logo thương hiệu F&B (loại bỏ 'Your logo' & 'localhost:8069')
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('web.base.url.freeze', 'True')
        cur_url = ICP.get_param('web.base.url') or ''
        if not cur_url or 'localhost' in cur_url or '127.0.0.1' in cur_url:
            ICP.set_param('web.base.url', 'http://twistable-robotics-galleria.ngrok-free.dev')

        try:
            with file_open('crm_fnb_customer_care/static/description/icon.png', 'rb') as f:
                logo_b64 = base64.b64encode(f.read())
            companies = self.env['res.company'].sudo().search([('uses_default_logo', '=', True)])
            if companies and logo_b64:
                companies.write({'logo': logo_b64})
        except Exception as e:
            _logger.warning("[F&B CRM] Không thể tự động cập nhật logo công ty: %s", e)

        # 7. Đồng bộ mẫu Email hóa đơn POS Tiếng Việt chuẩn F&B (vượt qua cờ noupdate=1 của point_of_sale)
        pos_tmpl = self.env.ref('point_of_sale.email_template_pos_receipt', raise_if_not_found=False)
        if pos_tmpl:
            pos_tmpl.sudo().write({
                'name': 'POS F&B: Hóa đơn điện tử gửi khách hàng',
                'subject': 'Hóa đơn điện tử từ {{ object.config_id.name }} (Mã đơn: {{ object.pos_reference or object.name }})',
                'body_html': Markup(
                    "<div style='margin: 0; padding: 16px; font-family: Arial, Helvetica, sans-serif; font-size: 14px; color: #1e293b; line-height: 1.6;'>"
                    "<t t-set='client_name' t-value='object.partner_id.name'/>"
                    "<t t-set='store_name' t-value='object.config_id.name or object.company_id.name'/>"
                    "<t t-set='company_name' t-value=\"object.company_id.name or 'Hệ thống Nhà hàng F&amp;B'\"/>"
                    "<t t-set='cashier_name' t-value=\"object.user_id.name or 'Nhân viên Thu ngân'\"/>"
                    "<t t-set='base_url' t-value='object.get_base_url()'/>"
                    "<t t-set='tz' t-value=\"object.company_id.partner_id.tz or 'Asia/Ho_Chi_Minh'\"/>"
                    "<t t-set='lg' t-value=\"object.partner_id.lang or user.lang or 'vi_VN'\"/>"
                    "<div style='border-bottom: 2px solid #f59e0b; padding-bottom: 10px; margin-bottom: 16px;'>"
                    "<strong style='font-size: 16px; color: #b45309;'><t t-out='company_name'>Hệ thống Nhà hàng F&amp;B</t></strong>"
                    "<span style='color: #64748b; font-size: 13px;'> — <t t-out='store_name'>Chi nhánh</t></span>"
                    "</div>"
                    "<div>"
                    "<t t-if='client_name'>Kính chào Quý khách <strong><t t-out='client_name'>Khách hàng</t></strong>,</t>"
                    "<t t-else=''>Kính chào Quý khách hàng thân mến,</t>"
                    "</div><br/>"
                    "<div>Chân thành cảm ơn Quý khách đã tin tưởng và dùng bữa tại <strong><t t-out='store_name'>Chi nhánh</t></strong>!</div>"
                    "<div>Đính kèm theo email này là biên lai thanh toán chi tiết của Quý khách:</div>"
                    "<div style='background-color: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 12px 16px; margin: 14px 0;'>"
                    "<div>• <strong>Mã biên lai:</strong> <t t-out='object.pos_reference or object.name'>Order-0001</t></div>"
                    "<div>• <strong>Thời gian thanh toán:</strong> <t t-out=\"format_datetime(dt=object.date_order, tz=tz, dt_format='dd/MM/yyyy HH:mm', lang_code=lg) or ''\">25/10/2026 19:30</t></div>"
                    "<div>• <strong>Thu ngân phục vụ:</strong> <t t-out='cashier_name'>NV Thu Ngân 1</t></div>"
                    "<div>• <strong>Tổng thanh toán:</strong> <strong style='color: #16a34a;'><t t-out=\"format_amount(object.amount_total, object.currency_id) or ''\">0 ₫</t></strong></div>"
                    "</div>"
                    "<div>Nếu cần hỗ trợ thêm hoặc đóng góp ý kiến về chất lượng món ăn và dịch vụ, Quý khách có thể truy cập cổng thông tin tại "
                    "<a t-att-href='base_url' style='color: #2563eb; text-decoration: none; font-weight: bold;'><t t-out='base_url'>https://fnb.example.com</t></a> "
                    "hoặc phản hồi trực tiếp lại email này.</div><br/>"
                    "<div>Kính chúc Quý khách thật nhiều sức khỏe và hẹn sớm được đón tiếp Quý khách lần sau!</div><br/>"
                    "<div>Trân trọng,<br/><strong>Đội ngũ Chăm sóc Khách hàng — <t t-out='store_name'>Chi nhánh</t></strong></div>"
                    "</div>"
                ),
            })

        # 8. Làm sạch triệt để tracking nội bộ zone_code và thuật ngữ kỹ thuật cũ (ZONE_*, DS-CCRE) trong lịch sử Chatter/Activity
        zone_field = self.env['ir.model.fields'].sudo().search([
            ('model', '=', 'crm.fnb.ticket'),
            ('name', '=', 'zone_code'),
        ], limit=1)
        if zone_field:
            old_trackings = self.env['mail.tracking.value'].sudo().search([('field_id', '=', zone_field.id)])
            if old_trackings:
                old_trackings.unlink()

        replacements = [
            (' (ZONE_CRITICAL)', ''),
            ('(ZONE_CRITICAL)', 'Mức khẩn cấp'),
            ('ZONE_CRITICAL', 'Mức khẩn cấp'),
            (' (ZONE_WARNING)', ''),
            ('(ZONE_WARNING)', 'Mức cảnh báo'),
            ('ZONE_WARNING', 'Mức cảnh báo'),
            (' (ZONE_SAFE)', ''),
            ('(ZONE_SAFE)', 'Khách hài lòng'),
            ('ZONE_SAFE', 'Khách hài lòng'),
            (' (ZONE_NEUTRAL)', ''),
            ('(ZONE_NEUTRAL)', 'Mức trung tính'),
            ('ZONE_NEUTRAL', 'Mức trung tính'),
            ('Phân vùng Tọa độ 2D', 'Mức độ Rủi ro'),
            ('thuật toán DS-CCRE', 'Hệ thống Đánh giá Rủi ro'),
            ('DS-CCRE', 'Đánh giá Rủi ro CSKH'),
            (' (x1.10)', ''),
            (' (x1.15)', ''),
            (' (x1.20)', ''),
            (' (x1.25)', ''),
            (' (x1.30)', ''),
            (' (x1.50)', ''),
            (' (x1.00)', ''),
            ('???? [KH???N C???P 12H] Cu???c g???i Ch??m s??c H??a gi???i - Kh??ch h??ng ch??a h??i l??ng', '🚨 [KHẨN CẤP 12H] Cuộc gọi Chăm sóc Hòa giải - Khách hàng chưa hài lòng'),
        ]
        dirty_msgs = self.env['mail.message'].sudo().search([
            '|', '|', '|', '|', '|',
            ('body', 'ilike', 'ZONE_'),
            ('body', 'ilike', 'DS-CCRE'),
            ('body', 'ilike', 'Phân vùng Tọa độ 2D'),
            ('body', 'ilike', '&lt;b&gt;'),
            ('body', 'ilike', '(x1.'),
            ('body', 'ilike', '????'),
        ])
        for msg in dirty_msgs:
            new_body = str(msg.body or '')
            for old_str, new_str in replacements:
                new_body = new_body.replace(old_str, new_str)
            if '&lt;b&gt;' in new_body or '&lt;br/&gt;' in new_body:
                new_body = html.unescape(new_body)
            if new_body != str(msg.body or ''):
                msg.write({'body': Markup(new_body)})

        dirty_acts = self.env['mail.activity'].sudo().search([
            '|', '|',
            ('note', 'ilike', 'ZONE_'),
            ('note', 'ilike', 'DS-CCRE'),
            ('summary', 'ilike', 'DS-CCRE'),
        ])
        for act in dirty_acts:
            new_note = str(act.note or '')
            new_sum = str(act.summary or '')
            for old_str, new_str in replacements:
                new_note = new_note.replace(old_str, new_str)
                new_sum = new_sum.replace(old_str, new_str)
            act.write({'note': Markup(new_note), 'summary': new_sum})


    # ---------- Nhận diện vai trò Stage (theo XML ID, không phụ thuộc sequence) ----------
    @api.model
    def _get_stage_role_map(self):
        """Trả về dict {stage_id: role} cho 3 giai đoạn chuẩn. Giai đoạn is_closed luôn là 'closed'."""
        role_map = {}
        for xmlid, role in (
            ('crm_fnb_customer_care.stage_new', 'new'),
            ('crm_fnb_customer_care.stage_in_progress', 'in_progress'),
            ('crm_fnb_customer_care.stage_resolved', 'resolved'),
        ):
            stage = self.env.ref(xmlid, raise_if_not_found=False)
            if stage:
                role_map[stage.id] = role
        return role_map

    @api.model
    def _get_stage_role(self, stage, role_map=None):
        if not stage:
            return 'other'
        if stage.is_closed:
            return 'closed'
        role_map = role_map if role_map is not None else self._get_stage_role_map()
        return role_map.get(stage.id, 'other')

    @api.model
    def _get_stage_by_role(self, role):
        xmlid = {
            'new': 'crm_fnb_customer_care.stage_new',
            'in_progress': 'crm_fnb_customer_care.stage_in_progress',
            'resolved': 'crm_fnb_customer_care.stage_resolved',
        }.get(role)
        if xmlid:
            return self.env.ref(xmlid, raise_if_not_found=False) or self.env['crm.fnb.ticket.stage']
        if role == 'closed':
            return self.env['crm.fnb.ticket.stage'].search([('is_closed', '=', True)], order='sequence asc', limit=1)
        return self.env['crm.fnb.ticket.stage']

    @api.depends('stage_id', 'stage_id.is_closed')
    def _compute_stage_code(self):
        role_map = self._get_stage_role_map()
        for rec in self:
            rec.stage_code = self._get_stage_role(rec.stage_id, role_map)

    @api.depends('acknowledge_date', 'create_date')
    def _compute_mtta_minutes(self):
        for rec in self:
            if rec.acknowledge_date and rec.create_date:
                delta = (rec.acknowledge_date - rec.create_date).total_seconds() / 60.0
                rec.mtta_minutes = round(max(delta, 0.0), 1)
            else:
                rec.mtta_minutes = 0.0

    @api.depends('create_date', 'close_date', 'resolved_date', 'sla_deadline', 'is_archive_requested')
    def _compute_sla_metrics(self):
        now = fields.Datetime.now()
        for rec in self:
            # 1. Tính MTTR (Giờ giải quyết)
            end_date = rec.close_date or rec.resolved_date
            if end_date and rec.create_date:
                delta_hrs = (end_date - rec.create_date).total_seconds() / 3600.0
                rec.mttr_hours = round(max(delta_hrs, 0.0), 1)
            else:
                rec.mttr_hours = 0.0

            # 2. Đánh giá trạng thái SLA (Issue L22: Tạm hoãn SLA khi đang chờ duyệt lưu trữ)
            if not rec.sla_deadline or rec.is_archive_requested:
                rec.sla_status = 'exempt'
            elif end_date:
                rec.sla_status = 'on_time' if end_date <= rec.sla_deadline else 'late'
            else:
                rec.sla_status = 'late' if now > rec.sla_deadline else 'on_time'

    @api.depends('activity_ids.activity_type_id', 'activity_ids.summary', 'activity_ids.date_deadline', 'grace_call_deadline')
    def _compute_has_scheduled_call(self):
        today = self._get_vn_today()
        max_grace = today + timedelta(days=1)
        for rec in self:
            call_acts = rec.activity_ids.filtered(
                lambda act: act.date_deadline and (
                    act.activity_type_id.category == 'phonecall'
                    or 'hẹn' in (act.summary or '').lower()
                )
            )
            if not call_acts:
                rec.has_scheduled_call = False
                continue
            if rec.grace_call_deadline:
                rec.has_scheduled_call = bool(
                    rec.grace_call_deadline >= today
                    and any(today <= act.date_deadline <= rec.grace_call_deadline for act in call_acts)
                )
            else:
                earliest = min(call_acts.mapped('date_deadline'))
                effective = min(earliest, max_grace) if earliest >= today else earliest
                rec.has_scheduled_call = bool(effective >= today)

    @api.depends_context('uid')
    def _compute_is_current_user_pos(self):
        """Kiểm tra quyền của User đang thao tác để ẩn/hiện trường cho POS"""
        is_pos = self.env.user.has_group('crm_fnb_customer_care.group_fnb_pos')
        for rec in self:
            rec.is_current_user_pos = is_pos

    @api.depends('branch_id.manager_ids')
    @api.depends_context('uid')
    def _compute_allowed_user_ids(self):
        current_user = self.env.user
        is_om = current_user.has_group('crm_fnb_customer_care.group_fnb_om') or \
            current_user.has_group('crm_fnb_customer_care.group_fnb_admin')

        om_group = self.env.ref(
            'crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
        admin_group = self.env.ref(
            'crm_fnb_customer_care.group_fnb_admin', raise_if_not_found=False)

        management_users = self.env['res.users']
        if om_group:
            management_users |= om_group.all_user_ids.filtered(lambda u: u.active)
        if admin_group:
            management_users |= admin_group.all_user_ids.filtered(lambda u: u.active)

        cskh_users = self._get_cskh_team_users()

        for rec in self:
            branch_managers = rec.branch_id.manager_ids.filtered(lambda u: u.active) if rec.branch_id else self.env['res.users']

            if is_om:
                # 1. OM / Admin: Được quyền phân công cho BM quán (nếu có chi nhánh) + Tất cả CSKH + OM/Admin
                allowed = branch_managers | cskh_users | management_users
                rec.allowed_user_ids = allowed if allowed else self.env['res.users'].search([('share', '=', False)])
            else:
                # 2. Nhân viên CSKH thông thường (Chống đùn đẩy):
                # - Có chi nhánh: BM quán + Chính user hiện tại (fallback OM/Admin nếu quán chưa có BM)
                # - Không có chi nhánh: Chính user hiện tại (fallback OM/Admin dự phòng)
                allowed = self.env['res.users']
                if branch_managers:
                    allowed |= branch_managers
                if not current_user.share:
                    allowed |= current_user
                if not branch_managers:
                    allowed |= management_users
                rec.allowed_user_ids = allowed if allowed else self.env['res.users'].search([('share', '=', False)])

    @api.depends_context('uid')
    def _compute_is_current_user_om(self):
        """Kiểm tra quyền của User đang thao tác để rẽ nhánh UI"""
        is_om = self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or \
            self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')
        for rec in self:
            rec.is_current_user_om = is_om

    @api.model
    def _default_stage_id(self):
        stage = self.env['crm.fnb.ticket.stage'].search(
            [], order='sequence asc', limit=1)
        return stage.id if stage else False

    @api.model
    def _read_group_stage_ids(self, stages, domain, order=None, **kwargs):
        return self.env['crm.fnb.ticket.stage'].search([])

    @api.depends('create_date', 'ticket_type_id.sla_hours')
    def _compute_sla_deadline(self):
        now = fields.Datetime.now()
        for rec in self:
            if rec.create_date and rec.ticket_type_id and rec.ticket_type_id.sla_hours > 0:
                base_deadline = rec.create_date + timedelta(hours=rec.ticket_type_id.sla_hours)
                # Chốt chặn bảo vệ vé QR khi Tái phân loại (Re-classification Safe-Guard):
                # Nếu vé QR đã tiếp nhận/đang xử lý và deadline tính theo create_date bị giật lùi về quá khứ,
                # hệ thống cộng giờ SLA từ thời điểm hiện tại để không bị "đột tử" late oan cho chi nhánh
                if rec.source in ('qr_static', 'qr_dynamic') and rec.stage_code not in ('new', False) and base_deadline < now:
                    rec.sla_deadline = now + timedelta(hours=rec.ticket_type_id.sla_hours)
                else:
                    rec.sla_deadline = base_deadline
            else:
                rec.sla_deadline = False

    @api.depends('partner_id')
    def _compute_is_walk_in_customer(self):
        for rec in self:
            rec.is_walk_in_customer = not bool(rec.partner_id)

    @api.constrains('partner_id', 'partner_name', 'phone', 'email')
    def _check_customer_identification(self):
        """Bắt buộc nhập ít nhất 1 trong các thông tin định danh: partner_id, partner_name, phone, email"""
        for rec in self:
            has_partner = bool(rec.partner_id)
            has_name = bool(rec.partner_name and rec.partner_name.strip())
            has_phone = bool(rec.phone and rec.phone.strip())
            has_email = bool(rec.email and rec.email.strip())
            if not (has_partner or has_name or has_phone or has_email):
                raise exceptions.ValidationError(
                    _("Vui lòng cung cấp ít nhất 1 thông tin định danh khách hàng: "
                      "Chọn Khách hàng thành viên, hoặc nhập Tên khách, Số điện thoại hoặc Email!")
                )

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        if self.partner_id:
            self.partner_name = self.partner_id.name
            self.phone = self.partner_id.phone
            self.email = self.partner_id.email
            if self.partner_id.fnb_customer_segment and self.partner_id.fnb_customer_segment.is_top_tier():
                self.priority = '3'

    @api.onchange('phone')
    def _onchange_phone(self):
        """Khi nhập SĐT, nếu chưa chọn khách hàng thì tự quét tìm trong danh bạ"""
        if self.phone and not self.partner_id:
            clean_phone = self.phone.strip()
            partners = self.env['res.partner'].search([
                ('is_internal_user', '=', False),
                '|', ('is_company', '=', False), ('is_fnb_customer', '=', True),
            ], limit=100)
            partner = partners.filtered(
                lambda p: (p.phone or '').strip() == clean_phone
                or (getattr(p, 'mobile', '') or '').strip() == clean_phone
            )[:1]
            if partner:
                self.partner_id = partner
                self.partner_name = partner.name
                if not self.email and partner.email:
                    self.email = partner.email
                if partner.fnb_customer_segment and partner.fnb_customer_segment.is_top_tier():
                    self.priority = '3'

    @api.onchange('email')
    def _onchange_email(self):
        """Khi nhập Email, nếu chưa chọn khách hàng thì tự quét tìm trong danh bạ"""
        if self.email and not self.partner_id:
            clean_email = self.email.strip()
            partner = self.env['res.partner'].search([
                ('email', '=ilike', clean_email),
                ('is_internal_user', '=', False),
                '|', ('is_company', '=', False), ('is_fnb_customer', '=', True),
            ], limit=1)
            if partner:
                self.partner_id = partner
                self.partner_name = partner.name
                if not self.phone and partner.phone:
                    self.phone = partner.phone
                if partner.fnb_customer_segment and partner.fnb_customer_segment.is_top_tier():
                    self.priority = '3'

    @api.depends('is_archive_requested')
    def _compute_has_pending_archive(self):
        for rec in self:
            # Kiểm tra trong DB xem có phiếu Archive nào của ticket này đang ở submitted không (Draft không khóa)
            pending_count = self.env['crm.fnb.archive.request'].search_count([
                ('ticket_id', '=', rec.id),
                ('state', '=', 'submitted')
            ])
            rec.has_pending_archive = pending_count > 0 or rec.is_archive_requested

    @api.model
    def _get_cskh_team_users(self):
        """Lấy danh sách các nhân viên trực thuộc đội CSKH (loại trừ cấp quản lý OM và Admin).
        Tự động nhận diện động theo số lượng user CSKH thực tế trong Database.
        """
        cskh_group = self.env.ref('crm_fnb_customer_care.group_fnb_cskh', raise_if_not_found=False)
        if not cskh_group:
            return self.env['res.users']
        om_group = self.env.ref('crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
        admin_group = self.env.ref('crm_fnb_customer_care.group_fnb_admin', raise_if_not_found=False)

        # Lấy các user active được gán trực tiếp vào nhóm CSKH
        cskh_users = cskh_group.user_ids.filtered(lambda u: u.active)
        # Loại trừ quản lý OM và Admin nếu có
        if om_group:
            cskh_users = cskh_users - om_group.all_user_ids
        if admin_group:
            cskh_users = cskh_users - admin_group.all_user_ids

        # Nếu không có user trực tiếp, fallback lấy all_user_ids active
        if not cskh_users:
            cskh_users = cskh_group.all_user_ids.filtered(lambda u: u.active)

        return cskh_users

    @api.model_create_multi
    def create(self, vals_list):
        current_user = self.env.user
        is_current_om = current_user.has_group('crm_fnb_customer_care.group_fnb_om') or \
            current_user.has_group('crm_fnb_customer_care.group_fnb_admin')
        is_current_cskh = current_user.has_group('crm_fnb_customer_care.group_fnb_cskh')
        is_current_pos = current_user.has_group('crm_fnb_customer_care.group_fnb_pos')

        # Chuẩn bị danh sách CSKH để cân bằng tải Round-Robin khi cần (Quét động theo DB)
        cskh_users = self._get_cskh_team_users()

        count_dict = {}
        if cskh_users:
            # Dùng .sudo() để đếm chính xác số vé mở toàn hệ thống, không bị ảnh hưởng bởi Record Rule của người tạo
            ticket_counts = self.env['crm.fnb.ticket'].sudo()._read_group(
                [('cskh_id', 'in', cskh_users.ids), ('stage_id.is_closed', '=', False)],
                ['cskh_id'], ['__count']
            )
            count_dict = {u.id: 0 for u in cskh_users}
            for cskh, count in ticket_counts:
                uid = cskh.id if cskh else False
                if uid in count_dict:
                    count_dict[uid] = count

        def get_round_robin_cskh_id():
            if not cskh_users:
                admin_user = self.env.ref('base.user_admin', raise_if_not_found=False)
                return admin_user.id if admin_user else False
            min_count = min(count_dict.values())
            candidates = [uid for uid, c in count_dict.items() if c == min_count]
            if len(candidates) == 1:
                chosen_user_id = candidates[0]
            else:
                last_tickets = self.env['crm.fnb.ticket'].sudo().search(
                    [('cskh_id', 'in', candidates)],
                    order='id desc',
                    limit=len(candidates) * 5
                )
                last_ticket_map = {}
                for t in last_tickets:
                    if t.cskh_id.id not in last_ticket_map:
                        last_ticket_map[t.cskh_id.id] = t.id
                chosen_user_id = min(candidates, key=lambda uid: last_ticket_map.get(uid, 0))
            count_dict[chosen_user_id] += 1
            return chosen_user_id

        for vals in vals_list:
            # 0. Cấp mã tự sinh TK-00001 từ ir.sequence
            vals['code'] = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.ticket') or 'TK-00001'

            # RÀNG BUỘC ĐỊNH DANH: Bắt buộc ít nhất 1 trong các thông tin (Khách hàng / Tên / SĐT / Email)
            has_partner = bool(vals.get('partner_id'))
            has_name = bool(vals.get('partner_name') and str(vals.get('partner_name')).strip())
            has_phone = bool(vals.get('phone') and str(vals.get('phone')).strip())
            has_email = bool(vals.get('email') and str(vals.get('email')).strip())
            if not (has_partner or has_name or has_phone or has_email):
                raise exceptions.ValidationError(
                    _("Vui lòng cung cấp ít nhất 1 thông tin định danh khách hàng: "
                      "Chọn Khách hàng thành viên, hoặc nhập Tên khách, Số điện thoại hoặc Email!")
                )

            # 1. Tự động nhận diện nguồn nếu là POS tạo
            if is_current_pos and not vals.get('source'):
                vals['source'] = 'pos'

            # 2. Tự động bắt chi nhánh nếu chưa có và người tạo có liên kết POS config
            if not vals.get('branch_id'):
                pos_session = self.env['pos.session'].sudo().search([
                    ('user_id', '=', current_user.id),
                    ('state', '!=', 'closed')
                ], limit=1)
                if pos_session and pos_session.config_id.fnb_branch_id:
                    vals['branch_id'] = pos_session.config_id.fnb_branch_id.id
                else:
                    branch = self.env['fnb.branch'].search([('manager_ids', 'in', current_user.id)], limit=1)
                    if branch:
                        vals['branch_id'] = branch.id

            # 3. Tự động gán Người xử lý (user_id) nếu chưa có (như khi tạo nhanh từ POS):
            assigned_user_id = vals.get('user_id')
            if not assigned_user_id:
                branch_managers = self.env['res.users']
                if vals.get('branch_id'):
                    branch = self.env['fnb.branch'].browse(vals['branch_id'])
                    branch_managers = branch.manager_ids.filtered(lambda u: u.active)
                if branch_managers:
                    assigned_user_id = branch_managers[0].id
                elif is_current_cskh and not is_current_om:
                    assigned_user_id = current_user.id
                else:
                    om_group = self.env.ref('crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
                    admin_group = self.env.ref('crm_fnb_customer_care.group_fnb_admin', raise_if_not_found=False)
                    om_users = om_group.all_user_ids.filtered(lambda u: u.active) if om_group else self.env['res.users']
                    admin_users = admin_group.all_user_ids.filtered(lambda u: u.active) if admin_group else self.env['res.users']
                    pure_om_users = om_users - admin_users
                    if pure_om_users:
                        assigned_user_id = pure_om_users[0].id
                    elif admin_users:
                        assigned_user_id = admin_users[0].id
                    else:
                        admin_user = self.env.ref('base.user_admin', raise_if_not_found=False)
                        assigned_user_id = admin_user.id if admin_user else False
                vals['user_id'] = assigned_user_id

            # 4. Phân luồng CSKH Giám sát (cskh_id):
            if not vals.get('cskh_id'):
                if is_current_cskh and not is_current_om:
                    # CSKH trực tiếp tạo -> Gán chính người đó làm CSKH giám sát
                    vals['cskh_id'] = current_user.id
                elif is_current_om:
                    # OM / Admin tạo:
                    # - Nếu người xử lý là CSKH -> Bạn CSKH đó tự theo dõi kiêm giám sát
                    # - Nếu người xử lý là BM hoặc người khác -> Cân bằng tải Round-Robin giao cho 1 CSKH giám sát
                    if assigned_user_id in cskh_users.ids:
                        vals['cskh_id'] = assigned_user_id
                    elif count_dict:
                        vals['cskh_id'] = get_round_robin_cskh_id()
                    else:
                        vals['cskh_id'] = current_user.id
                elif count_dict:
                    # POS hoặc nguồn khác -> Cân bằng tải Round-Robin cho CSKH ít vé nhất
                    vals['cskh_id'] = get_round_robin_cskh_id()
                else:
                    admin_user = self.env.ref('base.user_admin', raise_if_not_found=False)
                    if admin_user:
                        vals['cskh_id'] = admin_user.id
            # 5. Đồng bộ thông tin định danh khách hàng & Khách vãng lai:
            if vals.get('partner_id'):
                partner = self.env['res.partner'].browse(vals['partner_id'])
                if not vals.get('phone') and partner.phone:
                    vals['phone'] = partner.phone
                if not vals.get('email') and partner.email:
                    vals['email'] = partner.email
                if not vals.get('partner_name'):
                    vals['partner_name'] = partner.name
            elif not vals.get('partner_name'):
                if vals.get('phone') or vals.get('email'):
                    vals['partner_name'] = vals.get('phone') or vals.get('email')

            # 6. Tự động ưu tiên Khách ở Hạng Cao Nhất (Top Tier -> tự động nâng thành Khẩn cấp '3')
            if vals.get('partner_id'):
                partner = self.env['res.partner'].browse(vals['partner_id'])
                try:
                    partner.sudo()._check_and_promote_tier_if_eligible()
                except Exception as e:
                    _logger.error("[Ticket JIT Tier Check] Lỗi thăng hạng JIT cho khách %s: %s", partner.id, e)
                if partner.fnb_customer_segment and partner.fnb_customer_segment.is_top_tier():
                    if not vals.get('priority') or vals.get('priority') in ['0', '1']:
                        vals['priority'] = '3'

            # 6. Tự động tính SLA Deadline nếu có loại vé
            if vals.get('ticket_type_id') and not vals.get('sla_deadline'):
                ticket_type = self.env['crm.fnb.ticket.type'].browse(vals['ticket_type_id'])
                if ticket_type.sla_hours > 0:
                    vals['sla_deadline'] = fields.Datetime.now() + timedelta(hours=ticket_type.sla_hours)

        tickets = super(CRMFNBTicket, self).create(vals_list)

        # L13 & Issue 1: Sinh Activity To-Do "Tiếp nhận sự cố" cho người xử lý khi vé tạo ở trạng thái Mới (nếu chưa có To-Do)
        for ticket in tickets:
            if ticket.stage_code == 'new' and ticket.user_id:
                if self.env.context.get('skip_ticket_ack_activity') or (ticket.source in ('qr_static', 'qr_dynamic') and ticket.is_recovery_needed):
                    continue

                # Nếu đã có Activity Tiếp nhận/Cứu vãn (do survey.py broadcast tạo) thì bỏ qua tránh trùng lặp
                existing_ack = self.env['mail.activity'].sudo().search_count([
                    ('res_model', '=', 'crm.fnb.ticket'),
                    ('res_id', '=', ticket.id),
                    ('summary', 'ilike', 'TIẾP NHẬN'),
                ])
                if existing_ack > 0:
                    continue

                try:
                    todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
                    if not todo_type:
                        todo_type = self.env['mail.activity.type'].sudo().search([('category', '=', 'default')], limit=1)
                    if not todo_type:
                        todo_type = self.env['mail.activity.type'].sudo().search([], limit=1)

                    bot_user = self.env.ref('base.user_root', raise_if_not_found=False) or self.env.ref('base.user_admin', raise_if_not_found=False)
                    act_model = self.env['mail.activity'].with_user(bot_user).with_context(
                        mail_activity_quick_update=True,
                        mail_auto_subscribe_no_notify=True,
                        skip_fnb_call_limit=True,
                    ) if bot_user else self.env['mail.activity'].sudo().with_context(
                        mail_activity_quick_update=True,
                        mail_auto_subscribe_no_notify=True,
                        skip_fnb_call_limit=True,
                    )
                    act_model.create({
                        'res_id': ticket.id,
                        'res_model_id': self.env['ir.model']._get_id('crm.fnb.ticket'),
                        'activity_type_id': todo_type.id if todo_type else False,
                        'summary': '⚡ [TIẾP NHẬN] Có sự cố F&B mới phát sinh cần tiếp nhận!',
                        'user_id': ticket.user_id.id,
                        'date_deadline': fields.Date.context_today(ticket),
                    })
                except Exception as e:
                    _logger.warning("[Ticket Acknowledge Activity] Không thể tạo To-Do tiếp nhận cho vé %s: %s", ticket.id, e)

        return tickets

    def write(self, vals):
        # 1. RÀO CHẮN STAGE: Quét thẳng DB để chặn kéo thả Stage nếu có phiếu ĐÃ GỬI DUYỆT (submitted)
        if 'stage_id' in vals:
            for rec in self:
                has_submitted_archive = self.env['crm.fnb.archive.request'].search_count([
                    ('ticket_id', '=', rec.id),
                    ('state', '=', 'submitted')
                ])
                if has_submitted_archive > 0 or rec.is_archive_requested:
                    raise exceptions.UserError(
                        _("Lỗi Bảo Mật: Không thể chuyển Giai đoạn (Stage) khi Ticket đang có yêu cầu Lưu trữ đang chờ duyệt!"))

        # 2. RÀO CHẮN FORM: Khóa các field thông tin nghiệp vụ khi đã Gửi duyệt (cho phép các field hệ thống/SLA/Archive)
        for rec in self:
            if rec.is_archive_requested:
                allowed_system_keys = [
                    'active', 'is_archive_requested', 'stage_id', 'close_date', 'message_follower_ids', 'message_ids', 'activity_ids',
                    'activity_state', 'activity_user_id', 'activity_type_icon', 'activity_type_id', 'activity_summary', 'activity_exception_decoration', 'activity_exception_icon',
                    'sla_status', 'mttr_hours', 'mtta_minutes', 'callback_status', 'is_recovery_needed'
                ]
                forbidden_keys = [key for key in vals.keys() if key not in allowed_system_keys]
                if forbidden_keys:
                    raise exceptions.UserError(
                        _("Ticket này đang bị khóa vì có yêu cầu Lưu trữ đang chờ duyệt!"))

        # 2b. MA TRẬN KHÓA TRƯỜNG DỮ LIỆU THEO GIAI ĐOẠN (Phase 1 - Issue 3 Readonly Matrix)
        skip_readonly = (
            self.env.su or
            self.env.context.get('skip_readonly_discipline', False) or
            self.env.context.get('skip_stage_discipline', False)
        )
        is_om_or_admin = (
            self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or
            self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin') or
            self.env.user.has_group('base.group_system')
        )

        if not skip_readonly:
            role_map = self._get_stage_role_map()
            for rec in self:
                current_role = self._get_stage_role(rec.stage_id, role_map)

                # RÀO CHẮN 1: Khi vé đã qua giai đoạn 'New' (in_progress, resolved, closed)
                if current_role != 'new':
                    # 1a. Nhóm Định danh Sự cố (Ground Truth): Bất biến tuyệt đối với mọi user
                    ground_truth_fields = {'branch_id', 'source', 'partner_id', 'pos_reference'}
                    tampered_gt = set(vals.keys()) & ground_truth_fields
                    for f in list(tampered_gt):
                        current_val = getattr(rec, f)
                        val_in_vals = vals[f]
                        if hasattr(current_val, 'id'):
                            if current_val.id == val_in_vals or (not current_val and not val_in_vals):
                                tampered_gt.remove(f)
                        elif current_val == val_in_vals or (not current_val and not val_in_vals):
                            tampered_gt.remove(f)

                    if tampered_gt:
                        raise exceptions.UserError(_(
                            "Dữ liệu định danh đã khóa: Không thể thay đổi Chi nhánh, Nguồn tiếp nhận, Khách hàng hoặc Mã bill POS "
                            "khi vé '%s' đang trong quá trình xử lý hoặc đã hoàn tất!", rec.display_name))

                    # 1b. Nhóm Phân cấp & Cam kết SLA: Chỉ OM / Admin mới được điều chuyển hoặc thay đổi
                    if not is_om_or_admin:
                        sla_mgmt_fields = {'ticket_type_id', 'sla_deadline', 'user_id'}
                        tampered_sla = set(vals.keys()) & sla_mgmt_fields
                        for f in list(tampered_sla):
                            current_val = getattr(rec, f)
                            val_in_vals = vals[f]
                            if hasattr(current_val, 'id'):
                                if current_val.id == val_in_vals or (not current_val and not val_in_vals):
                                    tampered_sla.remove(f)
                            elif current_val == val_in_vals or (not current_val and not val_in_vals):
                                tampered_sla.remove(f)

                        if tampered_sla:
                            raise exceptions.UserError(_(
                                "Quyền hạn không đủ: Chỉ Giám đốc Vận hành (OM) hoặc Quản trị viên mới được điều chuyển Người xử lý, "
                                "thay đổi Loại vé hoặc Hạn chót SLA của vé '%s' sau khi đã tiếp nhận!", rec.display_name))

                # RÀO CHẮN 2: Khi vé đã ở 'Resolved' hoặc 'Closed'
                if current_role in ('resolved', 'closed'):
                    # Chặn sửa Người xử lý, Mức ưu tiên và Phương án xử lý khi đã ở giai đoạn này
                    # (Cho phép ghi nếu 'stage_id' cũng nằm trong vals để hỗ trợ đóng vé hoặc mở lại vé có kiểm soát)
                    if 'stage_id' not in vals:
                        frozen_res_fields = {'user_id', 'priority', 'resolution_notes', 'resolution_chips_payload'}
                        tampered_res = set(vals.keys()) & frozen_res_fields
                        for f in list(tampered_res):
                            current_val = getattr(rec, f)
                            val_in_vals = vals[f]
                            if hasattr(current_val, 'id'):
                                if current_val.id == val_in_vals or (not current_val and not val_in_vals):
                                    tampered_res.remove(f)
                            elif current_val == val_in_vals or (not current_val and not val_in_vals):
                                tampered_res.remove(f)

                        if tampered_res:
                            raise exceptions.UserError(_(
                                "Không thể chỉnh sửa Người xử lý, Mức ưu tiên hoặc Phương án xử lý khi vé '%s' "
                                "đã được giải quyết hoặc đóng vĩnh viễn!", rec.display_name))

                # RÀO CHẮN 3: Khi vé đã ở 'Closed' (Đóng băng toàn bộ nội dung hồ sơ)
                if current_role == 'closed':
                    frozen_content_fields = {
                        'name', 'description', 'internal_notes', 'resolution_notes', 'resolution_chips_payload',
                        'partner_name', 'phone', 'email', 'user_id', 'priority'
                    }
                    tampered_content = set(vals.keys()) & frozen_content_fields
                    for f in list(tampered_content):
                        current_val = getattr(rec, f)
                        val_in_vals = vals[f]
                        if hasattr(current_val, 'id'):
                            if current_val.id == val_in_vals or (not current_val and not val_in_vals):
                                tampered_content.remove(f)
                        elif current_val == val_in_vals or (not current_val and not val_in_vals):
                            tampered_content.remove(f)

                    if tampered_content:
                        raise exceptions.UserError(_(
                            "Hồ sơ sự cố đã đóng vĩnh viễn: Toàn bộ thông tin trên vé '%s' đã được đóng băng để lưu trữ và kiểm toán! "
                            "Mọi thông tin bổ sung vui lòng ghi nhận qua Chatter.", rec.display_name))

        # 2.5. ĐỒNG BỘ TỰ ĐỘNG SMART RESOLUTION CHIPS -> RESOLUTION_NOTES
        if 'resolution_chips_payload' in vals and 'resolution_notes' not in vals:
            parsed_payload = self._parse_resolution_chips_payload(vals.get('resolution_chips_payload'))
            vals['resolution_notes'] = self._compose_resolution_notes_from_payload(parsed_payload)

        # 3. KỶ LUẬT GIAI ĐOẠN 1 CHIỀU NGHIÊM NGẶT (Phase 1 - Issue 2 Strict State Machine)
        ack_recs = self.env['crm.fnb.ticket']
        resolve_recs = self.env['crm.fnb.ticket']
        if 'stage_id' in vals:
            new_stage = self.env['crm.fnb.ticket.stage'].browse(vals['stage_id'])
            role_map = self._get_stage_role_map()
            target_role = self._get_stage_role(new_stage, role_map)
            skip_discipline = self.env.context.get('skip_stage_discipline', False)

            for rec in self:
                if rec.stage_id == new_stage:
                    continue
                current_role = self._get_stage_role(rec.stage_id, role_map)

                if not skip_discipline:
                    # 3a. Từ New: Chỉ được sang In Progress. Chặn nhảy cóc sang Resolved / Closed.
                    if current_role == 'new':
                        if target_role != 'in_progress':
                            raise exceptions.UserError(_(
                                "Không thể chuyển vé '%s' từ giai đoạn 'Mới' sang '%s'!\n"
                                "Vé bắt buộc phải được Tiếp nhận xử lý (Đang xử lý) trước khi giải quyết hoặc hoàn tất.",
                                rec.display_name, new_stage.name))

                    # 3b. Từ In Progress: Chỉ được sang Resolved.
                    # Chặn lùi về New và Chặn nhảy tắt sang Closed (ngoại trừ luồng nội bộ hệ thống).
                    elif current_role == 'in_progress':
                        if target_role == 'new':
                            raise exceptions.UserError(_(
                                "Kỷ luật quy trình: Không thể chuyển lùi vé '%s' từ 'Đang xử lý' về 'Mới'!",
                                rec.display_name))
                        elif target_role == 'closed':
                            raise exceptions.UserError(_(
                                "Không thể đóng tắt vé '%s' từ 'Đang xử lý' sang 'Đóng'!\n"
                                "Vé cần chuyển sang 'Đã giải quyết' để xác nhận phương án giải quyết với khách hàng trước khi Đóng.",
                                rec.display_name))
                        elif target_role == 'resolved':
                            # Ràng buộc: Không được giải quyết nếu cuộc gọi cứu vãn còn pending
                            if rec.callback_status == 'pending':
                                raise exceptions.UserError(_(
                                    "Vé '%s' đang có cuộc gọi cứu vãn khách hàng chưa hoàn tất!\n"
                                    "Vui lòng thực hiện cuộc gọi cứu vãn (bấm 'Xác Nhận Cuộc Gọi') trước khi hoàn tất giải quyết.",
                                    rec.display_name))

                    # 3c. Từ Resolved: Chỉ được sang Closed.
                    # Chặn lùi về New. Chặn lùi về In Progress nếu không qua nút Reopen có kiểm soát.
                    elif current_role == 'resolved':
                        if target_role == 'new':
                            raise exceptions.UserError(_(
                                "Hành động không hợp lệ: Không thể chuyển lùi vé đã giải quyết '%s' về 'Mới'!",
                                rec.display_name))
                        elif target_role == 'in_progress':
                            if not self.env.context.get('reopening_ticket'):
                                raise exceptions.UserError(_(
                                    "Không thể kéo lùi vé đã giải quyết '%s' về 'Đang xử lý'!\n"
                                    "Nếu khách hàng phản ánh lại hoặc cần xử lý tiếp, vui lòng bấm nút '[Mở lại xử lý]' trên chi tiết vé.",
                                    rec.display_name))

                    # 3d. Từ Closed: Khóa sổ hoàn toàn, chặn mọi hành vi kéo lùi lại bất kỳ giai đoạn nào.
                    elif current_role == 'closed':
                        # Van an toàn: Cho phép OM / Admin mở lại vé qua nút Reopen có kiểm soát
                        if target_role == 'in_progress' and self.env.context.get('reopening_ticket'):
                            is_om_or_admin = (
                                self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or
                                self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin') or
                                self.env.user.has_group('base.group_system')
                            )
                            if not is_om_or_admin:
                                raise exceptions.UserError(_(
                                    "Quyền hạn không đủ: Chỉ Giám đốc Vận hành (OM) hoặc Quản trị viên mới có quyền Mở lại vé đã Đóng! (Vé: %s)",
                                    rec.display_name))
                        else:
                            raise exceptions.UserError(_(
                                "Hồ sơ đã khóa sổ: Vé '%s' đã ở trạng thái Đóng (Closed) và không thể thay đổi giai đoạn!",
                                rec.display_name))

                # 3e. Bắt buộc Phương án xử lý (Smart Chips & Anti-Spam Guard 4 lớp) khi rời giai đoạn mở để hoàn tất
                if target_role in ('resolved', 'closed') and current_role not in ('resolved', 'closed'):
                    if not skip_discipline:
                        payload_raw = (
                            vals['resolution_chips_payload']
                            if 'resolution_chips_payload' in vals
                            else rec.resolution_chips_payload
                        )
                        notes = vals['resolution_notes'] if 'resolution_notes' in vals else rec.resolution_notes
                        rec._validate_resolution_before_resolve(payload_raw, notes)
                    if not rec.resolved_date and 'resolved_date' not in vals:
                        resolve_recs |= rec

                # 3f. Ghi nhận tiếp nhận (MTTA) khi vào 'Đang xử lý' lần đầu
                if target_role == 'in_progress' and not rec.acknowledge_date and 'acknowledge_date' not in vals:
                    ack_recs |= rec

        # 4. LOGIC NGÀY ĐÓNG & TỰ ĐỘNG DỌN DẸP PHIẾU NHÁP LƯU TRỮ
        if 'stage_id' in vals:
            stage = self.env['crm.fnb.ticket.stage'].browse(vals['stage_id'])
            if stage.is_closed:
                vals['close_date'] = fields.Datetime.now()
            else:
                vals['close_date'] = False

            # Tự động hủy các phiếu lưu trữ ở dạng Nháp (draft) còn treo khi vé được giải quyết / đóng
            role_map = self._get_stage_role_map()
            target_role = self._get_stage_role(stage, role_map)
            if stage.is_closed or target_role in ('resolved', 'closed'):
                draft_requests = self.env['crm.fnb.archive.request'].sudo().search([
                    ('ticket_id', 'in', self.ids),
                    ('state', '=', 'draft')
                ])
                if draft_requests:
                    draft_requests.write({'state': 'cancelled'})
                    for d_req in draft_requests:
                        d_req.message_post(body="Phiếu nháp tự động hủy do Ticket đã hoàn tất giải quyết / đóng.")

        res = super(CRMFNBTicket, self).write(vals)
        if vals.get('active') is False:
            self._cleanup_archived_ticket_activities()

        # 5. ĐÓNG DẤU THỜI GIAN SAU KHI CHUYỂN STAGE THÀNH CÔNG
        if ack_recs or resolve_recs:
            now = fields.Datetime.now()
            current_user = self.env.user
            is_om_or_admin = current_user.has_group('crm_fnb_customer_care.group_fnb_om') or \
                             current_user.has_group('crm_fnb_customer_care.group_fnb_admin') or \
                             current_user.has_group('base.group_system')

            for rec in ack_recs:
                stamp = {'acknowledge_date': now}
                old_handler = rec.user_id
                reassigned = False

                if not current_user.share:
                    if not is_om_or_admin:
                        # Đội ngũ tuyến đầu (Quản lý chi nhánh / CSKH): Tự động sang tên khi tiếp nhận
                        if old_handler != current_user:
                            stamp['user_id'] = current_user.id
                            reassigned = bool(old_handler)
                    else:
                        # Cấp lãnh đạo giám sát (OM/Admin): Chỉ gán nếu vé đang vô chủ
                        if not old_handler:
                            stamp['user_id'] = current_user.id

                super(CRMFNBTicket, rec).write(stamp)

                # Chuyển giao các Hoạt động (mail.activity) còn mở sang cho người tiếp nhận thực tế
                if stamp.get('user_id') and stamp['user_id'] == current_user.id and old_handler and old_handler != current_user:
                    open_acts = self.env['mail.activity'].sudo().search([
                        ('res_model', '=', 'crm.fnb.ticket'),
                        ('res_id', '=', rec.id),
                        ('user_id', '=', old_handler.id),
                    ])
                    if open_acts:
                        open_acts.sudo().write({'user_id': current_user.id})

                # L13: Tự động hoàn thành To-Do "Tiếp nhận sự cố" khi vé được tiếp nhận
                ack_acts = self.env['mail.activity'].sudo().search([
                    ('res_model', '=', 'crm.fnb.ticket'),
                    ('res_id', '=', rec.id),
                    ('summary', 'ilike', 'TIẾP NHẬN'),
                ])
                if ack_acts:
                    ack_acts.action_done()

                local_dt = fields.Datetime.context_timestamp(rec.with_context(tz=rec.env.user.tz or 'Asia/Saigon'), now)
                transfer_msg = ""
                if reassigned and old_handler:
                    transfer_msg = Markup(_("<br/>🔄 Đã <b>chuyển giao quyền xử lý &amp; hoạt động To-Do</b> từ <b>%s</b> sang <b>%s</b>.")) % (
                        html.escape(old_handler.name or ''),
                        html.escape(current_user.name or ''),
                    )
                rec.message_post(
                    body=Markup(_("Đã <b>tiếp nhận xử lý</b> sự cố lúc <b>%s</b> bởi <b>%s</b> (MTTA: %s phút).%s")) % (
                        local_dt.strftime('%H:%M %d/%m/%Y'),
                        html.escape(current_user.name or ''),
                        rec.mtta_minutes,
                        transfer_msg,
                    ),
                    subtype_xmlid='mail.mt_note',
                )
            if resolve_recs:
                super(CRMFNBTicket, resolve_recs).write({'resolved_date': now})
                # Tự động hoàn tất các Activity tồn đọng của vé
                resolve_recs.activity_ids.action_done()
                # Cầu nối Ngày 1 -> Ngày 2: Kích hoạt luồng đóng vé & khảo sát theo ngữ cảnh
                if not self.env.context.get('skip_closing_notification'):
                    resolve_recs._handle_closing_notification()

        # 6. KÍCH HOẠT TÍNH TOÁN KPI REAL-TIME KHI ĐÓNG VÉ (SLA Compliance & MTTR)
        if 'stage_id' in vals or 'close_date' in vals:
            for rec in self:
                if rec.close_date:
                    self.env['crm.fnb.kpi.target'].sudo().refresh_kpi_for_event(
                        metrics=['sla_compliance', 'mttr_hours'],
                        branch_ids=[rec.branch_id.id] if rec.branch_id else None,
                        dates=rec.close_date.date()
                    )

        # 7. TỰ ĐỘNG DỌN DẸP TO-DO TỒN ĐỌNG (ZOMBIE ACTIVITIES) KHI VÉ ĐÃ GIẢI QUYẾT HOẶC ĐÃ ĐÓNG
        if 'stage_id' in vals:
            target_stage = self.env['crm.fnb.ticket.stage'].browse(vals['stage_id'])
            role_map = self._get_stage_role_map()
            target_role = self._get_stage_role(target_stage, role_map)
            if target_stage.is_closed or target_role in ('resolved', 'closed'):
                tickets_with_acts = self.filtered(lambda t: t.activity_ids)
                if tickets_with_acts:
                    tickets_with_acts.activity_ids.sudo().action_done()

        return res

    # ---------- PHASE 1 - NGÀY 2: CẦU NỐI KHẢO SÁT (KS-xxxxx) & ĐA LUỒNG ĐÓNG VÉ ----------
    @api.depends('survey_response_ids', 'survey_response_ids.code', 'survey_response_ids.token', 'survey_response_ids.state')
    def _compute_survey_info(self):
        for rec in self:
            surveys = rec.survey_response_ids.sorted(lambda s: (s.create_date or fields.Datetime.now(), s.id), reverse=True)
            rec.survey_count = len(surveys)
            latest = surveys[:1]
            rec.latest_survey_id = latest.id if latest else False
            rec.survey_code = latest.code if latest else False
            rec.survey_token = latest.token if latest else False
            rec.survey_url = latest.survey_url if latest else False
            rec.survey_state = latest.state if latest else False

    def action_view_survey_responses(self):
        """Smart Button: Mở phiếu khảo sát KS-xxxxx gắn với Ticket."""
        self.ensure_one()
        surveys = self.survey_response_ids
        action = {
            'name': _('Phiếu Khảo Sát Hài Lòng (%s)', self.display_name),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.fnb.survey.response',
            'domain': [('ticket_id', '=', self.id)],
            'context': {'default_ticket_id': self.id},
        }
        if len(surveys) == 1:
            action.update({
                'view_mode': 'form',
                'res_id': surveys.id,
            })
        else:
            action.update({
                'view_mode': 'list,form',
            })
        return action

    def _find_recent_survey_within_days(self, days=3, customer_email=''):
        """
        Kiểm tra Rate-limit chống spam khảo sát (TC-SPAM-01 / EC-04):
        Trả về phiếu khảo sát đã gửi trong vòng `days` ngày gần nhất của cùng khách hàng.
        """
        self.ensure_one()
        cutoff = fields.Datetime.now() - timedelta(days=days)
        or_domains = []
        if self.partner_id:
            or_domains.append(('partner_id', '=', self.partner_id.id))
        if customer_email:
            or_domains.append(('email', '=ilike', customer_email))
        if not or_domains:
            return self.env['crm.fnb.survey.response']

        if len(or_domains) == 2:
            identity_domain = ['|'] + or_domains
        else:
            identity_domain = or_domains

        domain = [
            ('ticket_id', '!=', self.id),
            ('sent_date', '>=', cutoff),
            ('state', 'in', ('sent', 'completed')),
        ] + identity_domain
        return self.env['crm.fnb.survey.response'].sudo().search(domain, order='sent_date desc, id desc', limit=1)

    def _handle_closing_notification(self):
        """
        Hook Đa Luồng Đóng Vé Theo Ngữ Cảnh (Gói Ngày 2):
        1. action_on_close == 'none' (Sự vụ nội bộ - EC-02):
           -> Đóng vé trực tiếp sang Closed, không gửi mail, không sinh khảo sát.
        2. action_on_close == 'send_thank_you' (Khen ngợi / Góp ý - TC-TY-01):
           -> Gửi Thư cảm ơn tri ân ấm áp (tuyệt đối KHÔNG kèm link khảo sát), tự động chuyển sang Closed.
        3. action_on_close == 'send_survey' (Khiếu nại / Sự cố):
           - Không có Email (90-95% khách F&B - TC-SURV-02 / EC-01):
             -> Ghi log Chatter & Tự động đóng thẳng sang Closed.
           - Dính Rate-limit 3 ngày (TC-SPAM-01 / EC-04):
             -> Bỏ qua khảo sát tránh làm phiền, ghi log Chatter & Tự động đóng sang Closed.
           - Có Email & hợp lệ (TC-SURV-01):
             -> Tạo phiếu crm.fnb.survey.response (KS-xxxxx + Token 32 ký tự), gửi email mời chấm điểm,
                giữ vé ở Resolved chờ khách đánh giá.
        """
        Template = self.env['crm.fnb.survey.template'].sudo()
        SurveyResp = self.env['crm.fnb.survey.response'].sudo()
        Mail = self.env['mail.mail'].sudo()
        stage_closed = self._get_stage_by_role('closed')
        now = fields.Datetime.now()

        for rec in self:
            action = rec.ticket_type_id.action_on_close if rec.ticket_type_id else 'send_survey'
            customer_email = (rec.email or (rec.partner_id.email if rec.partner_id else '') or '').strip()

            # NHÁNH 3: SỰ VỤ NỘI BỘ (action_on_close == 'none')
            if action == 'none':
                close_vals = {'closing_action_taken': 'direct_closed'}
                if stage_closed:
                    close_vals.update({'stage_id': stage_closed.id, 'close_date': now})
                super(CRMFNBTicket, rec).write(close_vals)
                rec.message_post(
                    body=Markup(_(
                        "🔒 <b>Sự vụ nội bộ (Không gửi khảo sát):</b> "
                        "Hệ thống tự động hoàn tất và chuyển phiếu sang trạng thái <b>Đã đóng (Closed)</b>."
                    )),
                    subtype_xmlid='mail.mt_note',
                )
                continue

            # NHÁNH 2: VÉ KHEN NGỢI / GÓP Ý (action_on_close == 'send_thank_you')
            if action == 'send_thank_you':
                tpl = Template.get_contextual_template('thank_you', ticket=rec)
                if customer_email:
                    subject = tpl.render_subject(rec) if tpl else _("[%s] Thư cảm ơn từ %s", rec.code, rec.branch_id.name or 'Nhà hàng F&B')
                    body_html = tpl.render_body(rec) if tpl else (
                        f"<p>Kính gửi <b>{html.escape(rec.partner_name or 'Quý khách')}</b>,</p>"
                        f"<p>Chân thành cảm ơn Quý khách đã dành lời khen ngợi và góp ý quý báu cho "
                        f"<b>{html.escape(rec.branch_id.name or 'Nhà hàng F&B')}</b>.</p>"
                        f"<p>Rất mong sớm được đón tiếp Quý khách trong những lần tiếp theo!</p>"
                    )
                    Mail.create({
                        'subject': subject,
                        'email_to': customer_email,
                        'body_html': body_html,
                        'model': 'crm.fnb.ticket',
                        'res_id': rec.id,
                    })
                    mail_note = Markup(_(
                        "💌 <b>ĐÃ GỬI THƯ CẢM ƠN TRI ÂN:</b><br/>"
                        "• <b>Người nhận:</b> %s (%s)<br/>"
                        "• <b>Tiêu đề:</b> %s<br/>"
                        "• <b>Quy tắc:</b> Gửi thư tri ân ấm áp, <i>tuyệt đối không đính kèm link khảo sát</i> làm phiền khách hàng.<br/>"
                        "• <b>Trạng thái phiếu:</b> Tự động chuyển sang <b>Đã đóng (Closed)</b>."
                    )) % (rec.partner_name or _('Quý khách'), customer_email, subject)
                else:
                    mail_note = Markup(_(
                        "💌 <b>Đóng phiếu Khen ngợi / Góp ý:</b> Khách hàng không có Email nên bỏ qua gửi thư điện tử, "
                        "tự động chuyển thẳng sang <b>Đã đóng (Closed)</b>."
                    ))

                close_vals = {'closing_action_taken': 'thank_you_sent'}
                if stage_closed:
                    close_vals.update({'stage_id': stage_closed.id, 'close_date': now})
                super(CRMFNBTicket, rec).write(close_vals)
                rec.message_post(body=mail_note, subtype_xmlid='mail.mt_note')
                continue

            # NHÁNH 1: VÉ KHIẾU NẠI / SỰ CỐ (action_on_close == 'send_survey')
            # 1A. Chốt chặn L04: Vé có nguồn gốc Khảo sát QR (Tĩnh / Động) hoặc đã có khảo sát ban đầu hoàn tất
            # -> Tuyệt đối không gửi khảo sát đóng vé lần 2 (Issue L04 & Spec Mục 1.3 / Câu hỏi 2)
            has_initial_survey = bool(rec.survey_response_ids.filtered(lambda s: s.state == 'completed'))
            is_qr_source = rec.source in ('qr_static', 'qr_dynamic') or has_initial_survey

            if is_qr_source:
                close_vals = {'closing_action_taken': 'direct_closed'}
                if stage_closed:
                    close_vals.update({'stage_id': stage_closed.id, 'close_date': now})
                super(CRMFNBTicket, rec).write(close_vals)
                if stage_closed and rec.branch_id:
                    self.env['crm.fnb.kpi.target'].sudo().refresh_kpi_for_event(
                        metrics=['sla_compliance', 'mttr_hours'],
                        branch_ids=[rec.branch_id.id],
                        dates=now.date()
                    )
                rec.message_post(
                    body=Markup(_(
                        "ℹ️ <b>Vé có nguồn gốc từ Khảo sát QR / Đã có đánh giá ban đầu (ISSUE-L04):</b><br/>"
                        "Khách hàng đã thực hiện đánh giá tại bàn/hóa đơn lúc ghi nhận sự cố. "
                        "Hệ thống tự động bỏ qua việc gửi khảo sát đóng vé lần 2 để tránh làm phiền khách hàng, "
                        "bảo toàn dữ liệu CSAT gốc và tự động chuyển phiếu sang <b>Đã đóng (Closed)</b>."
                    )),
                    subtype_xmlid='mail.mt_note',
                )
                continue

            # 1B. Khách KHÔNG có Email (90-95% khách tại quán) -> Auto-close sang Closed (TC-SURV-02 / EC-01)
            if not customer_email:
                close_vals = {'closing_action_taken': 'no_email_auto_closed'}
                if stage_closed:
                    close_vals.update({'stage_id': stage_closed.id, 'close_date': now})
                super(CRMFNBTicket, rec).write(close_vals)
                rec.message_post(
                    body=Markup(_(
                        "ℹ️ <b>Khách hàng không có địa chỉ Email (Đặc thù 90–95%% khách tại quán):</b><br/>"
                        "Hệ thống bỏ qua bước gửi email khảo sát và tự động chuyển thẳng phiếu sang trạng thái "
                        "<b>Đã đóng (Closed)</b> để giải phóng ca trực."
                    )),
                    subtype_xmlid='mail.mt_note',
                )
                continue

            # 1B. Kiểm tra Rate-limit 3 ngày chống spam khảo sát (TC-SPAM-01 / EC-04)
            recent_survey = rec._find_recent_survey_within_days(days=3, customer_email=customer_email)
            if recent_survey:
                close_vals = {'closing_action_taken': 'rate_limited_auto_closed'}
                if stage_closed:
                    close_vals.update({'stage_id': stage_closed.id, 'close_date': now})
                super(CRMFNBTicket, rec).write(close_vals)
                sent_str = fields.Datetime.to_string(recent_survey.sent_date) if recent_survey.sent_date else ''
                rec.message_post(
                    body=Markup(_(
                        "🛡️ <b>Chống Spam Khảo Sát (Rate-limit 3 ngày):</b><br/>"
                        "Khách hàng <b>%s</b> (%s) vừa nhận phiếu khảo sát <b>[%s]</b> (Phiếu <b>%s</b>) lúc %s.<br/>"
                        "Hệ thống tự động bỏ qua việc gửi email khảo sát trùng lặp và chuyển phiếu sang <b>Đã đóng (Closed)</b>."
                    )) % (
                        rec.partner_name or _('Quý khách'),
                        customer_email,
                        recent_survey.code,
                        recent_survey.ticket_code or '',
                        sent_str,
                    ),
                    subtype_xmlid='mail.mt_note',
                )
                continue

            # 1C. Khách CÓ Email & hợp lệ -> Tạo phiếu khảo sát KS-xxxxx + Gửi Email kèm link Token 32 ký tự (TC-SURV-01)
            tpl = Template.get_contextual_template('survey', ticket=rec)
            survey_rec = SurveyResp.create({
                'ticket_id': rec.id,
                'template_id': tpl.id if tpl else False,
                'state': 'sent',
                'sent_date': now,
            })
            subject = tpl.render_subject(rec, survey_rec) if tpl else _(
                "[%s] Mời Quý khách đánh giá chất lượng xử lý sự cố (%s)", rec.code, survey_rec.code)
            intro_html = tpl.render_body(rec, survey_rec) if tpl else (
                f"<p>Kính gửi <b>{html.escape(rec.partner_name or 'Quý khách')}</b>,</p>"
                f"<p>Nhà hàng <b>{html.escape(rec.branch_id.name or 'F&B')}</b> đã hoàn tất xử lý phản hồi "
                f"<b>[{html.escape(rec.code or '')}]</b> của Quý khách.</p>"
            )
            email_body = (
                f"{intro_html}"
                f"<div style='margin: 20px 0;'>"
                f"<a href='{html.escape(survey_rec.survey_url)}' "
                f"style='background:#d97706;color:#ffffff;padding:12px 24px;border-radius:8px;text-decoration:none;font-weight:bold;display:inline-block;'>"
                f"⭐ Đánh Giá Mức Độ Hài Lòng Ngay ({html.escape(survey_rec.code)})</a>"
                f"</div>"
                f"<p style='font-size:12px;color:#6b7280;'>Hoặc truy cập trực tiếp đường dẫn: {html.escape(survey_rec.survey_url)}</p>"
            )
            Mail.create({
                'subject': subject,
                'email_to': customer_email,
                'body_html': email_body,
                'model': 'crm.fnb.ticket',
                'res_id': rec.id,
            })
            super(CRMFNBTicket, rec).write({'closing_action_taken': 'survey_sent'})
            rec.message_post(
                body=Markup(_(
                    "📨 <b>ĐÃ KHỞI TẠO & GỬI KHẢO SÁT HÀI LÒNG [%s]:</b><br/>"
                    "• <b>Khách hàng:</b> %s (%s)<br/>"
                    "• <b>Mẫu khảo sát:</b> %s<br/>"
                    "• <b>Token bảo mật (32 ký tự):</b> <code>%s</code><br/>"
                    "• <b>Cổng Web chấm điểm:</b> <a href='%s' target='_blank'>%s</a>"
                )) % (
                    survey_rec.code,
                    rec.partner_name or _('Quý khách'),
                    customer_email,
                    tpl.name if tpl else _('Mẫu mặc định (Fallback)'),
                    survey_rec.token,
                    survey_rec.survey_url,
                    survey_rec.survey_url,
                ),
                subtype_xmlid='mail.mt_note',
            )

    # ---------- PHASE 1 - NGÀY 3: ĐỘNG CƠ CỨU VÃN 1-ROUND & THUẬT TOÁN DS-CCRE ----------
    @api.model
    def _evaluate_service_recovery_standalone(self, csat_score, nps_score, customer_feedback='', partner=None, ticket_type=None, exclude_ticket_id=None):
        """
        Thuật toán Đa Điều Kiện Động Đánh Giá Nguy Cơ Rời Bỏ & Kích Hoạt Cứu Vãn (DS-CCRE)
        - Tầng 1: Chuẩn hóa không gian tọa độ 2D (X, Y) và Phân vùng Boundary Zones.
        - Tầng 2: Tính Chỉ số Nguy cơ Rời bỏ Churn (CRS) liên tục với hệ số động (Zero hardcoding).
        - Tầng 3: Phân cấp SLA hành động và Ngoại lệ Tâm lý học Khách VIP.
        Có thể gọi từ Ticket hoặc trực tiếp từ Khảo Sát QR (Tĩnh/Động).
        """
        csat = max(1, min(5, int(csat_score) if csat_score else 3))
        nps = max(0, min(10, int(nps_score) if nps_score is not None and nps_score is not False else 5))

        X = (csat - 1) / 4.0
        Y = nps / 10.0

        if X >= 0.75:
            zone_code = 'ZONE_SAFE'  # CSAT 4-5 sao: Khách thỏa mãn tại chỗ -> Early Exit
            return {
                'is_recovery_needed': False,
                'callback_status': 'none',
                'risk_level': 'safe',
                'churn_risk_score': round(100.0 * (1.0 - (0.70 * X + 0.30 * Y)), 1),
                'sla_hours': 0,
                'zone_code': zone_code,
                'is_vip_silent_care': False,
                'recovery_reason': _(
                    "💚 KHÁCH THỎA MÃN: CSAT %s★, NPS %sđ. "
                    "Sự cố đã được giải quyết tốt tại quán. Tuyệt đối không gọi điện làm phiền khách."
                ) % (csat, nps)
            }
        elif X <= 0.25:
            zone_code = 'ZONE_CRITICAL'  # CSAT 1-2 sao: Bất mãn bộc phát
        elif X == 0.50 and Y <= 0.40:
            zone_code = 'ZONE_WARNING'   # CSAT 3 sao & NPS 0-4đ: Bất mãn ngầm
        else:
            zone_code = 'ZONE_NEUTRAL'   # CSAT 3 sao & NPS 5-10đ: Hòa hoãn / Bình thường

        # -------------------------------------------------------------
        # TẦNG 2: THUẬT TOÁN TÍNH CHỈ SỐ NGUY CƠ RỜI BỎ ĐỘNG (CRS)
        # -------------------------------------------------------------
        base_risk = 100.0 * (1.0 - (0.70 * X + 0.30 * Y))

        tier = partner.fnb_customer_segment if (partner and partner.fnb_customer_segment) else False
        M_tier = tier.churn_risk_weight if (tier and tier.churn_risk_weight and tier.churn_risk_weight > 0) else 1.0
        tier_name = tier.name if tier else _("Chưa phân hạng")

        type_base = ticket_type.incident_severity_weight if (ticket_type and ticket_type.incident_severity_weight > 0) else 1.0
        type_name = ticket_type.name if ticket_type else _("Mặc định")

        prior_tickets = 0
        if partner:
            stage_prog = self._get_stage_by_role('in_progress')
            stage_resolv = self._get_stage_by_role('resolved')
            valid_stages = self.env['crm.fnb.ticket.stage'].search([
                '|', ('id', 'in', [s.id for s in (stage_prog, stage_resolv) if s]),
                ('is_closed', '=', True)
            ])
            domain = [
                ('partner_id', '=', partner.id),
                ('create_date', '>=', fields.Datetime.now() - relativedelta(days=30)),
                ('stage_id', 'in', valid_stages.ids),
            ]
            if exclude_ticket_id:
                domain.append(('id', '!=', exclude_ticket_id))
            prior_tickets = self.env['crm.fnb.ticket'].search_count(domain)
        delta_recurrence = 0.15 if prior_tickets > 0 else 0.0
        M_severity = min(1.50, type_base + delta_recurrence)

        words = (customer_feedback or '').strip().split()
        word_count = len(words)
        M_feedback = 1.0 + min(0.15, 0.05 * math.log(1.0 + word_count)) if word_count > 0 else 1.0

        final_crs = min(100.0, base_risk * M_tier * M_severity * M_feedback)
        final_crs = round(final_crs, 1)

        # -------------------------------------------------------------
        # TẦNG 3: ĐIỀU PHỐI HÀNH ĐỘNG & TÂM LÝ HỌC KHÁCH VIP
        # -------------------------------------------------------------
        # Tôn chỉ Zero Hardcode & Hybrid Tiering linh hoạt (Issue L12):
        # Nhận diện khách hàng thuộc nhóm ưu tiên dựa trên thuộc tính số/cấu hình động (hoàn toàn không check tên chuỗi 'vip')
        effective_care_tiers = self.env['crm.fnb.customer.tier'].get_effective_care_tiers() if hasattr(self.env['crm.fnb.customer.tier'], 'get_effective_care_tiers') else self.env['crm.fnb.customer.tier']
        is_vip = bool(tier and (tier.churn_risk_weight >= 1.25 or tier.is_top_tier() or (tier in effective_care_tiers)))
        partner_name_display = partner.name if partner else _('Khách vãng lai')

        if is_vip and zone_code == 'ZONE_NEUTRAL':
            return {
                'is_recovery_needed': False,
                'callback_status': 'none',
                'risk_level': 'neutral',
                'churn_risk_score': final_crs,
                'sla_hours': 0,
                'zone_code': zone_code,
                'is_vip_silent_care': True,
                'recovery_reason': _(
                    "⭐ NGOẠI LỆ KHÁCH VIP - CHĂM SÓC NGẦM TẠI QUÁN: "
                    "Khách VIP [%s] đánh giá mức trung tính (CSAT %s★, NPS %sđ). "
                    "TUYỆT ĐỐI KHÔNG GỌI ĐIỆN THOẠI làm phiền. "
                    "Hệ thống bật cờ chăm sóc đặc biệt: Quản lý sẽ trực tiếp ra bàn tiếp đón "
                    "và mời món tráng miệng trong lần ghé tiếp theo."
                ) % (partner_name_display, csat, nps)
            }

        if zone_code == 'ZONE_NEUTRAL':
            return {
                'is_recovery_needed': False,
                'callback_status': 'none',
                'risk_level': 'neutral',
                'churn_risk_score': final_crs,
                'sla_hours': 0,
                'zone_code': zone_code,
                'is_vip_silent_care': False,
                'recovery_reason': _(
                    "⚪ Vùng trung tính: Khách hàng đánh giá CSAT %s★, NPS %sđ. "
                    "Mức độ hài lòng ở ngưỡng chấp nhận được, hoàn tất xử lý không cần gọi cứu vãn."
                ) % (csat, nps)
            }

        if zone_code == 'ZONE_CRITICAL' and (is_vip or csat == 1 or final_crs >= 80.0):
            sla_hours = 12
            priority_label = "🚨 KHẨN CẤP (12H)"
        else:
            sla_hours = 24
            priority_label = "⚠️ TIÊU CHUẨN (24H)"

        recurrence_text = " (Khách từng gặp sự cố trong 30 ngày qua)" if delta_recurrence > 0 else ""
        reason_text = _(
            "%s - Khách hàng [%s - Hạng: %s] đánh giá chưa hài lòng (CSAT %s★, NPS %sđ)%s. "
            "Sự cố phản ánh: %s. "
            "Chỉ dẫn hành động: Nhân sự phụ trách cần chủ động liên hệ lắng nghe, nhận lỗi chân thành "
            "và đề xuất phương án khắc phục/bù đắp thỏa đáng trong vòng %s GIỜ!"
        ) % (
            priority_label,
            partner_name_display, tier_name,
            csat, nps, recurrence_text,
            type_name,
            sla_hours
        )

        return {
            'is_recovery_needed': True,
            'callback_status': 'pending',
            'risk_level': 'at_risk',
            'churn_risk_score': final_crs,
            'sla_hours': sla_hours,
            'zone_code': zone_code,
            'is_vip_silent_care': False,
            'recovery_reason': reason_text
        }

    def _evaluate_service_recovery(self, csat_score, nps_score, customer_feedback=''):
        self.ensure_one()
        return self._evaluate_service_recovery_standalone(
            csat_score=csat_score,
            nps_score=nps_score,
            customer_feedback=customer_feedback,
            partner=self.partner_id,
            ticket_type=self.ticket_type_id,
            exclude_ticket_id=self.id,
        )

    @api.model
    def _compute_courtesy_callback_deadline(self, start_dt, sla_hours):
        """
        Thuật toán Courtesy Night Freeze (Đóng băng giờ vàng lịch sự F&B ban đêm):
        - Khung giờ hoạt động lịch sự: 08:30 -> 21:00 (12.5 giờ hoạt động/ngày).
        - Khung giờ đóng băng ban đêm: 21:00 -> 08:30 sáng hôm sau (11.5 giờ đóng băng).
        - Nếu bật cấu hình 'crm_fnb.courtesy_freeze_enabled' (mặc định True):
          * Đưa start_dt về múi giờ địa phương (Asia/Ho_Chi_Minh).
          * Nếu thời điểm bắt đầu rơi vào khung đóng băng đêm (21:00 - 08:30):
            Tự động tua đến 08:30 sáng của ngày làm việc tiếp theo.
          * Phân bổ số giờ sla_hours chỉ trong khung 08:30 - 21:00. Khi chạm mốc 21:00,
            đóng băng toàn bộ đồng hồ đếm ngược và tiếp tục tính từ 08:30 sáng hôm sau.
          * Trả về kết quả theo chuẩn UTC để lưu vào database.
        - Nếu tắt cấu hình: Cộng dồn tuyến tính 24/7 thông thường.
        """
        if not start_dt:
            start_dt = fields.Datetime.now()

        ICP = self.env['ir.config_parameter'].sudo()
        freeze_enabled = ICP.get_param('crm_fnb.courtesy_freeze_enabled', 'True')
        if freeze_enabled not in (True, 'True', '1', 'true'):
            return start_dt + timedelta(hours=sla_hours)

        try:
            start_hour_val = float(ICP.get_param('crm_fnb.courtesy_freeze_start', '21.0'))
        except (ValueError, TypeError):
            start_hour_val = 21.0
        try:
            end_hour_val = float(ICP.get_param('crm_fnb.courtesy_freeze_end', '8.5'))
        except (ValueError, TypeError):
            end_hour_val = 8.5

        user_tz = self.env.user.tz or 'Asia/Ho_Chi_Minh'
        try:
            local_tz = pytz.timezone(user_tz)
        except Exception:
            local_tz = pytz.timezone('Asia/Ho_Chi_Minh')

        if not start_dt.tzinfo:
            utc_dt = pytz.utc.localize(start_dt)
        else:
            utc_dt = start_dt
        local_dt = utc_dt.astimezone(local_tz)

        def get_time_float(dt):
            return dt.hour + dt.minute / 60.0 + dt.second / 3600.0

        current_local = local_dt
        current_time_float = get_time_float(current_local)

        end_h = int(end_hour_val)
        end_m = int(round((end_hour_val - end_h) * 60))

        if current_time_float >= start_hour_val:
            next_day = current_local.date() + timedelta(days=1)
            current_local = local_tz.localize(datetime(next_day.year, next_day.month, next_day.day, end_h, end_m, 0))
        elif current_time_float < end_hour_val:
            today_date = current_local.date()
            current_local = local_tz.localize(datetime(today_date.year, today_date.month, today_date.day, end_h, end_m, 0))

        remaining_hours = float(sla_hours)

        while remaining_hours > 0:
            cur_float = get_time_float(current_local)
            available_today = max(0.0, start_hour_val - cur_float)

            if remaining_hours <= available_today:
                current_local = current_local + timedelta(hours=remaining_hours)
                remaining_hours = 0
            else:
                remaining_hours -= available_today
                next_day = current_local.date() + timedelta(days=1)
                current_local = local_tz.localize(datetime(next_day.year, next_day.month, next_day.day, end_h, end_m, 0))

        utc_result = current_local.astimezone(pytz.utc).replace(tzinfo=None)
        return utc_result

    def action_open_callback_wizard(self):
        """Mở popup wizard xác nhận cuộc gọi cứu vãn cho BM/CSKH"""
        self.ensure_one()
        if self.callback_status != 'pending':
            raise exceptions.UserError(_("Phiếu ticket không ở trạng thái Chờ gọi cứu vãn (Pending)."))
        return {
            'name': _("Xác Nhận Cuộc Gọi Cứu Vãn Khách Hàng"),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.fnb.callback.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_ticket_id': self.id,
            }
        }

    @api.model
    def _cron_auto_close_unanswered_surveys(self):
        """
        Tiến trình Cron quét định kỳ tự động đóng các vé ở 'Resolved'
        đã gửi khảo sát quá 3 ngày mà khách không đánh giá (TC-AUTOCLOSE-01).
        """
        now = fields.Datetime.now()
        threshold_date = now - relativedelta(days=3)
        stage_resolved = self._get_stage_by_role('resolved')
        stage_closed = self._get_stage_by_role('closed')
        if not stage_resolved or not stage_closed:
            return 0

        surveys = self.env['crm.fnb.survey.response'].sudo().search([
            ('state', '=', 'sent'),
            ('sent_date', '<=', threshold_date),
            ('ticket_id.stage_id', '=', stage_resolved.id),
        ])

        count = 0
        for survey in surveys:
            ticket = survey.ticket_id
            survey.write({'state': 'expired'})
            ticket.with_context(skip_closing_notification=True).write({
                'stage_id': stage_closed.id,
                'close_date': now,
                'callback_status': 'none',
                'closing_action_taken': 'survey_expired',
            })
            ticket.message_post(
                body=Markup(_(
                    "⏰ <b>Tự Động Đóng Vé Khảo Sát Quá Hạn:</b><br/>"
                    "Phiếu khảo sát <b>[%s]</b> đã gửi quá 3 ngày (từ %s) nhưng khách hàng không phản hồi.<br/>"
                    "Hệ thống tự động chuyển phiếu sang <b>Đã đóng (Closed)</b> và đánh dấu khảo sát là <b>Đã hết hạn (Expired)</b>."
                )) % (survey.code, fields.Datetime.to_string(survey.sent_date)),
                subtype_xmlid='mail.mt_note',
            )
            count += 1
        _logger.info("[F&B CRM] Auto-closed %s expired survey tickets.", count)
        return count

    # ---------- Smart Resolution Chips & Anti-Spam Guard 4 Lớp ----------
    @api.depends('ticket_type_id', 'ticket_type_id.resolution_keywords')
    def _compute_available_resolution_keywords(self):
        for rec in self:
            if rec.ticket_type_id:
                kw_list = rec.ticket_type_id.get_resolution_keywords_list()
            else:
                kw_list = list(GENERAL_RESOLUTION_KEYWORDS)
            rec.available_resolution_keywords = json.dumps(kw_list, ensure_ascii=False)

    @api.model
    def _parse_resolution_chips_payload(self, raw_payload):
        if not raw_payload:
            return {'tags': []}
        if isinstance(raw_payload, dict):
            data = raw_payload
        else:
            try:
                data = json.loads(raw_payload)
                if not isinstance(data, dict):
                    data = {}
            except (ValueError, TypeError):
                data = {}
        raw_tags = data.get('tags') or []
        tags = []
        if isinstance(raw_tags, list):
            for t in raw_tags:
                if isinstance(t, str) and t.strip() and t.strip() not in tags:
                    tags.append(t.strip())
        return {'tags': tags}

    @api.model
    def _compose_resolution_notes_from_payload(self, parsed_payload):
        tags = parsed_payload.get('tags') or []
        return "; ".join(tags)

    def _validate_resolution_before_resolve(self, payload_raw, notes):
        self.ensure_one()
        parsed = self._parse_resolution_chips_payload(payload_raw)
        tags = parsed['tags']

        if tags:
            return True

        clean_notes = (notes or '').strip()
        if not clean_notes:
            raise exceptions.ValidationError(_(
                "Vui lòng chọn ít nhất 1 phương án xử lý gợi ý trong tab 'Phương án xử lý' "
                "trước khi hoàn tất! (Vé: %s)", self.display_name
            ))

        # Tương thích ngược cho luồng ghi trực tiếp resolution_notes qua ORM (chặn ký tự rác < 10 ký tự hoặc toàn dấu câu)
        letter_words = re.findall(r'[^\W\d_]+', clean_notes, flags=re.UNICODE)
        if len(clean_notes) < 10 or len(letter_words) < 2:
            raise exceptions.ValidationError(_(
                "Vui lòng chọn ít nhất 1 phương án xử lý gợi ý trong tab 'Phương án xử lý' "
                "trước khi hoàn tất! (Vé: %s)", self.display_name
            ))
        return True

    # ---------- Nút bấm thao tác Stage trên Form ----------
    def action_acknowledge(self):
        """[Tiếp nhận sự cố]: New -> In Progress (ghi nhận MTTA trong write())."""
        in_progress = self._get_stage_by_role('in_progress')
        if not in_progress:
            raise exceptions.UserError(_("Không tìm thấy giai đoạn 'Đang xử lý' (In Progress) trong cấu hình!"))
        for rec in self:
            if rec.stage_code != 'new':
                raise exceptions.UserError(_("Chỉ vé ở giai đoạn 'Mới' mới cần Tiếp nhận. (Vé: %s)", rec.display_name))
        self.write({'stage_id': in_progress.id})
        return True

    def action_resolve(self):
        """[Đã giải quyết]: In Progress -> Resolved (bắt buộc resolution_notes, kiểm tra trong write())."""
        resolved = self._get_stage_by_role('resolved')
        if not resolved:
            raise exceptions.UserError(_("Không tìm thấy giai đoạn 'Đã giải quyết' (Resolved) trong cấu hình!"))
        for rec in self:
            if rec.stage_code != 'in_progress':
                raise exceptions.UserError(_("Chỉ vé đang ở giai đoạn 'Đang xử lý' mới có thể Hoàn tất. (Vé: %s)", rec.display_name))
            if rec.callback_status == 'pending':
                raise exceptions.UserError(_(
                    "Vé '%s' đang có cuộc gọi cứu vãn khách hàng chưa hoàn tất!\n"
                    "Vui lòng thực hiện cuộc gọi cứu vãn (bấm 'Xác Nhận Cuộc Gọi') trước khi hoàn tất giải quyết.",
                    rec.display_name))
        self.write({'stage_id': resolved.id})
        return True

    def action_reopen_ticket(self):
        """[Mở lại xử lý]: Resolved/Closed -> In Progress (Bắt buộc qua hành động chính thức, ghi nhận Chatter)"""
        in_progress = self._get_stage_by_role('in_progress')
        if not in_progress:
            raise exceptions.UserError(_("Không tìm thấy giai đoạn 'Đang xử lý' (In Progress) trong cấu hình!"))

        is_om_or_admin = (
            self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or
            self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin') or
            self.env.user.has_group('base.group_system')
        )
        for rec in self:
            if rec.stage_code not in ('resolved', 'closed'):
                raise exceptions.UserError(_("Chỉ vé ở giai đoạn 'Đã giải quyết' hoặc 'Đóng' mới có thể Mở lại xử lý! (Vé: %s)", rec.display_name))
            if rec.stage_code == 'closed' and not is_om_or_admin:
                raise exceptions.UserError(_("Chỉ Giám đốc Vận hành (OM) hoặc Quản trị viên mới có quyền Mở lại vé đã Đóng! (Vé: %s)", rec.display_name))

            origin_stage_name = rec.stage_id.name
            rec.with_context(reopening_ticket=True, skip_stage_discipline=True, skip_readonly_discipline=True).write({'stage_id': in_progress.id})
            rec.message_post(
                body=Markup(_(
                    "🔄 <b>MỞ LẠI XỬ LÝ SỰ CỐ (REOPEN TICKET):</b><br/>"
                    "Vé đã được mở lại từ <i>%s</i> về <b>Đang xử lý</b> bởi <b>%s</b>.<br/>"
                    "• <b>Lưu ý:</b> Vui lòng tiếp tục theo dõi và cập nhật phương án xử lý bổ sung cho khách hàng."
                )) % (origin_stage_name, html.escape(self.env.user.name or 'Người dùng')),
                subtype_xmlid='mail.mt_note'
            )
        return True

    # ---------- Leo thang quá hạn SLA lên OM (có hoãn 1 lần khi đang có lịch hẹn khách) ----------
    @api.model
    def _get_om_escalation_user(self):
        om_group = self.env.ref('crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
        admin_group = self.env.ref('crm_fnb_customer_care.group_fnb_admin', raise_if_not_found=False)
        om_users = om_group.all_user_ids.filtered(lambda u: u.active) if om_group else self.env['res.users']
        admin_users = admin_group.all_user_ids.filtered(lambda u: u.active) if admin_group else self.env['res.users']
        pure_om = om_users - admin_users
        if pure_om:
            return pure_om[0]
        if admin_users:
            return admin_users[0]
        return self.env.ref('base.user_admin', raise_if_not_found=False) or self.env['res.users']

    @api.model
    def _cron_update_overdue_sla_status(self):
        """Issue L10: Tự động quét và cập nhật sla_status = 'late' cho các vé đang mở đã quá hạn SLA.
        Chạy ngầm định kỳ đảm bảo cột lưu trữ sla_status luôn phản ánh đúng thực tế
        phục vụ bộ lọc tìm kiếm (filter_sla_late), bảng phân tích Pivot và Biểu đồ SLA."""
        now = fields.Datetime.now()
        domain = [
            ('stage_id.is_closed', '=', False),
            ('sla_deadline', '!=', False),
            ('sla_deadline', '<', now),
            ('sla_status', '!=', 'late'),
            ('is_archive_requested', '=', False),
        ]
        resolved = self._get_stage_by_role('resolved')
        if resolved:
            domain.append(('stage_id', '!=', resolved.id))
        overdue_tickets = self.search(domain)
        if overdue_tickets:
            overdue_tickets.with_context(tracking_disable=True).write({'sla_status': 'late'})
            _logger.info("[F&B CRM] Issue L10: Đã tự động cập nhật sla_status = 'late' cho %s vé quá hạn SLA.", len(overdue_tickets))
        return len(overdue_tickets)

    @api.model
    def _cron_escalate_overdue_tickets(self):
        """Quét vé quá hạn SLA chưa hoàn tất -> tạo To-Do cho OM.
        Vé đang có lịch hẹn cuộc gọi còn hiệu lực (has_scheduled_call)
        sẽ được TẠM HOÃN leo thang. Nếu đã qua ngày grace_call_deadline sẽ leo thang ngay.
        Loại trừ các vé đang có Yêu cầu lưu trữ (is_archive_requested) chờ duyệt."""
        # Issue L10: Đồng bộ trạng thái sla_status = 'late' cho toàn bộ vé quá hạn SLA đang mở
        self._cron_update_overdue_sla_status()

        domain = [
            ('is_escalated_to_om', '=', False),
            ('sla_deadline', '!=', False),
            ('sla_deadline', '<', fields.Datetime.now()),
            ('stage_id.is_closed', '=', False),
            ('is_archive_requested', '=', False),
        ]
        resolved = self._get_stage_by_role('resolved')
        if resolved:
            domain.append(('stage_id', '!=', resolved.id))
        tickets = self.search(domain)
        om_user = self._get_om_escalation_user()
        escalated, postponed = 0, 0
        for ticket in tickets:
            if ticket.has_scheduled_call:
                postponed += 1
                continue
            ticket._escalate_to_om(om_user)
            escalated += 1
        _logger.info("[F&B CRM] Escalation cron: %s vé leo thang lên OM, %s vé tạm hoãn do có lịch hẹn khách.",
                     escalated, postponed)
        return escalated, postponed

    def _escalate_to_om(self, om_user):
        today = self._get_vn_today()
        om_group = self.env.ref('crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
        admin_group = self.env.ref('crm_fnb_customer_care.group_fnb_admin', raise_if_not_found=False)
        om_user_ids = set()
        if om_group:
            om_user_ids.update(om_group.all_user_ids.ids)
        if admin_group:
            om_user_ids.update(admin_group.all_user_ids.ids)

        for rec in self:
            is_handler_om = bool(rec.user_id and rec.user_id.id in om_user_ids)
            missed_call = bool(rec.grace_call_deadline and rec.grace_call_deadline < today)

            if is_handler_om:
                # Chặn vòng lặp Self-Escalation: Người xử lý đã là OM/Admin thì không sinh To-Do trùng lặp
                chatter_msg = Markup(_(
                    "⚠️ Vé đã <b>quá hạn SLA</b>. Tuy nhiên người xử lý trực tiếp hiện tại đã là "
                    "<b>Lãnh đạo Vận hành (%s)</b> → Hệ thống ghi nhận cảnh báo và <b>không sinh To-Do leo thang trùng lặp</b>."
                )) % (html.escape(rec.user_id.name or _('OM')))
            elif missed_call:
                summary_text = _("Leo thang: Vé quá hạn SLA & Trễ lịch hẹn khách - %s", rec.display_name)
                note_text = _(
                    "Vé đã quá hạn SLA và nhân viên đã trễ lịch hẹn gọi khách (Hạn chót hẹn: %s). "
                    "Người xử lý hiện tại: %s.",
                    rec.grace_call_deadline.strftime('%d/%m/%Y'),
                    rec.user_id.name or _('Chưa phân công'),
                )
                chatter_msg = Markup(_(
                    "⚠️ Vé đã <b>quá hạn SLA</b> và <b>trễ lịch hẹn gọi khách</b> (Hạn hẹn: <b>%s</b>) "
                    "→ Đã tự động <b>leo thang lên Giám đốc Vận hành</b> (%s)."
                )) % (
                    rec.grace_call_deadline.strftime('%d/%m/%Y'),
                    html.escape(om_user.name if om_user else _('N/A')),
                )
            else:
                summary_text = _("Leo thang: Vé quá hạn SLA - %s", rec.display_name)
                note_text = _(
                    "Vé đã quá hạn SLA mà chưa hoàn tất và không có lịch hẹn khách. "
                    "Người xử lý hiện tại: %s.",
                    rec.user_id.name or _('Chưa phân công'),
                )
                chatter_msg = Markup(_(
                    "⚠️ Vé đã <b>quá hạn SLA</b> và được <b>leo thang lên Giám đốc Vận hành</b> (%s)."
                )) % (
                    html.escape(om_user.name if om_user else _('N/A')),
                )

            # Chỉ sinh To-Do cho OM nếu người xử lý KHÔNG PHẢI là OM/Admin
            if om_user and not is_handler_om:
                rec.sudo().with_context(
                    skip_fnb_call_limit=True,
                    mail_activity_quick_update=True,
                    mail_auto_subscribe_no_notify=True,
                ).activity_schedule(
                    'mail.mail_activity_data_todo',
                    user_id=om_user.id,
                    date_deadline=today,
                    summary=summary_text,
                    note=note_text,
                )
            super(CRMFNBTicket, rec.sudo()).write({'is_escalated_to_om': True})
            rec.sudo().message_post(
                body=chatter_msg,
                subtype_xmlid='mail.mt_note',
            )

    def _should_escalate_failed_callback_to_om(self):
        """
        Đánh giá leo thang có chọn lọc (Selective Escalation — Zero Hardcode) khi cứu vãn thất bại:
        Chỉ leo thang lên OM (Tầng A) nếu thỏa ít nhất 1 trong 3 tiêu chí định lượng:
        1. Khách VIP / Hạng ưu tiên: tier.churn_risk_weight >= 1.25, hoặc tier.is_top_tier(),
           hoặc nằm trong get_effective_care_tiers().
        2. Sự cố nghiêm trọng / Rủi ro khủng hoảng: ticket_type_id.incident_severity_weight >= 1.25
           hoặc churn_risk_score >= 80.0.
        3. Tái diễn (Recurrence): khách hàng có >= 1 ticket sự cố khác trong 30 ngày gần nhất.
        """
        self.ensure_one()
        reasons = []

        # 1. Khách VIP / Hạng ưu tiên (Zero Hardcode)
        tier = self.partner_id.fnb_customer_segment if (self.partner_id and self.partner_id.fnb_customer_segment) else False
        if tier and tier.active:
            tier_model = self.env['crm.fnb.customer.tier']
            effective_care_tiers = (
                tier_model.get_effective_care_tiers()
                if hasattr(tier_model, 'get_effective_care_tiers')
                else tier_model
            )
            if (tier.churn_risk_weight or 1.0) >= 1.25 or tier.is_top_tier() or tier in effective_care_tiers:
                reasons.append(_("Khách hàng hạng ưu tiên (%s)") % tier.name)

        # 2. Sự cố nghiêm trọng / Rủi ro khủng hoảng
        severity_weight = (self.ticket_type_id.incident_severity_weight or 1.0) if self.ticket_type_id else 1.0
        crs_val = float(self.churn_risk_score or 0.0)
        if severity_weight >= 1.25 or crs_val >= 80.0:
            reasons.append(
                _("Rủi ro/Nghiêm trọng cao (CRS: %.1f, Trọng số sự cố: %.2f)") % (crs_val, severity_weight)
            )

        # 3. Tái diễn (Recurrence trong 30 ngày gần nhất)
        cutoff_30d = fields.Datetime.now() - relativedelta(days=30)
        recurrence_count = 0
        if self.partner_id:
            recurrence_count = self.sudo().search_count([
                ('id', '!=', self.id),
                ('partner_id', '=', self.partner_id.id),
                ('create_date', '>=', cutoff_30d),
                ('active', '=', True),
            ])
        elif (self.phone or '').strip():
            recurrence_count = self.sudo().search_count([
                ('id', '!=', self.id),
                ('phone', '=', self.phone.strip()),
                ('create_date', '>=', cutoff_30d),
                ('active', '=', True),
            ])
        if recurrence_count >= 1:
            reasons.append(_("Khách hàng tái diễn sự cố (%s phiếu khác trong 30 ngày qua)") % recurrence_count)

        return bool(reasons), reasons

    def _escalate_failed_callback_to_om(self, notes=''):
        """
        Khi khách hàng dứt khoát từ chối giải pháp hòa giải (outcome='failed'):
        - Áp dụng Selective Escalation (Tầng A vs Tầng B):
          * Tầng A (thỏa >= 1 tiêu chí rủi ro cao): Bật is_escalated_to_om = True và sinh Activity To-Do
            rà soát khủng hoảng cho Giám đốc Vận hành (OM) trên phiếu đã tự động đóng (OM có thể bấm
            [Mở lại xử lý] nếu cần can thiệp đặc biệt). Nếu người gọi là OM/Admin, không sinh To-Do trùng.
          * Tầng B (ca phổ thông): Không bật is_escalated_to_om, không tạo To-Do làm phiền OM từng ca.
        Trả về dict {ticket.id: {'escalated': bool, 'reasons': list[str]}}.
        """
        today = self._get_vn_today()
        om_user = self._get_om_escalation_user()
        om_group = self.env.ref('crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
        admin_group = self.env.ref('crm_fnb_customer_care.group_fnb_admin', raise_if_not_found=False)
        om_user_ids = set()
        if om_group:
            om_user_ids.update(om_group.all_user_ids.ids)
        if admin_group:
            om_user_ids.update(admin_group.all_user_ids.ids)
        is_caller_om = bool(self.env.user and self.env.user.id in om_user_ids)

        results = {}
        for rec in self:
            should_escalate, reasons = rec._should_escalate_failed_callback_to_om()
            if not should_escalate:
                results[rec.id] = {'escalated': False, 'reasons': []}
                continue

            summary_text = _(
                "🚨 [KHẨN CẤP] Khách dứt khoát từ chối hòa giải - Cần Giám đốc Vận hành rà soát: %s",
                rec.display_name,
            )
            clean_notes = html.escape((notes or '').strip()).replace('\n', '<br/>')
            reasons_html = '<br/>'.join(f"&nbsp;&nbsp;– {html.escape(str(r))}" for r in reasons)
            note_html = Markup(
                "<div style='font-family: Arial, sans-serif; line-height: 1.5;'>"
                "<b style='color: #dc2626;'>⚠️ BÁO ĐỘNG ĐỎ (TẦNG A): CA CỨU VÃN THẤT BẠI (KHÁCH TỪ CHỐI HÒA GIẢI)</b><br/>"
                "• <b>Khách hàng:</b> %s (%s)<br/>"
                "• <b>Chi nhánh:</b> %s<br/>"
                "• <b>Người thực hiện cuộc gọi:</b> %s<br/>"
                "• <b>Tiêu chí kích hoạt leo thang:</b><br/>%s<br/>"
                "• <b>Ghi chú từ cuộc gọi:</b> <i>%s</i><br/>"
                "• <b>Hướng xử lý dành cho OM:</b> Phiếu đã tự động đóng theo quy tắc 1-Round Recovery. Nếu cần can thiệp đền bù đặc biệt cấp chuỗi, OM vui lòng bấm nút <b>[Mở lại xử lý]</b>."
                "</div>"
            ) % (
                html.escape(rec.partner_name or _('Khách lẻ')),
                html.escape(rec.phone or _('Chưa có SĐT')),
                html.escape(rec.branch_id.name if rec.branch_id else _('Chưa gán chi nhánh')),
                html.escape(self.env.user.name or _('Quản lý')),
                Markup(reasons_html),
                Markup(clean_notes) if clean_notes else _('Không có ghi chú'),
            )
            if om_user and not is_caller_om:
                rec.sudo().with_context(
                    skip_fnb_call_limit=True,
                    mail_activity_quick_update=True,
                    mail_auto_subscribe_no_notify=True,
                ).activity_schedule(
                    'mail.mail_activity_data_todo',
                    user_id=om_user.id,
                    date_deadline=today,
                    summary=summary_text,
                    note=note_html,
                )
            super(CRMFNBTicket, rec.sudo()).write({'is_escalated_to_om': True})
            results[rec.id] = {'escalated': True, 'reasons': [str(r) for r in reasons]}

        return results

    def _schedule_retry_callback_activity(self, notes=''):
        """
        Quy tắc 2-Touch (Phương án 1):
        Khi gọi cứu vãn Lần 1 khách chưa nhấc máy -> Tự động hẹn Activity 'Gọi lại lần 2' sau 4 tiếng
        (tuân thủ khung giờ lịch sự Courtesy Night Freeze).
        """
        now_dt = fields.Datetime.now()
        for rec in self:
            next_deadline_dt = rec._compute_courtesy_callback_deadline(now_dt, 4.0)
            tz_name = self.env.context.get('tz') or self.env.user.tz or 'Asia/Saigon'
            try:
                local_tz = pytz.timezone(tz_name)
            except Exception:
                local_tz = pytz.timezone('Asia/Saigon')
            local_deadline = pytz.utc.localize(next_deadline_dt).astimezone(local_tz)
            deadline_date = local_deadline.date()
            deadline_str = local_deadline.strftime('%H:%M ngày %d/%m/%Y')

            # Issue 1: Multi-BM Broadcast cho Lần 2 - Đảm bảo bất kỳ Quản lý nào của chi nhánh đang trực đều thấy To-Do
            target_managers = self.env['res.users']
            if rec.branch_id and rec.branch_id.manager_ids:
                target_managers = rec.branch_id.manager_ids.filtered(lambda u: u.active)
            if not target_managers:
                fallback_user = rec.callback_user_id or rec.user_id or self.env.user
                target_managers = fallback_user

            clean_notes = html.escape((notes or '').strip()).replace('\n', '<br/>')
            note_html = Markup(
                "<div style='font-family: Arial, sans-serif; line-height: 1.5;'>"
                "<b style='color: #d97706;'>📞 LỊCH HẸN GỌI LẠI CỨU VÃN LẦN 2 (SAU 4 GIỜ):</b><br/>"
                "• <b>Lý do hẹn lại:</b> Cuộc gọi lần 1 khách hàng chưa nhấc máy / bận.<br/>"
                "• <b>Thời hạn gọi lại dự kiến:</b> <b>%s</b><br/>"
                "• <b>Ghi chú lần 1:</b> <i>%s</i><br/>"
                "• <b>Lưu ý quy trình 2-Touch:</b> Đây là lần gọi lại duy nhất. Nếu lần 2 khách vẫn không bắt máy, hệ thống sẽ chốt đóng hoạt động cứu vãn để tránh làm phiền khách hàng."
                "</div>"
            ) % (
                html.escape(deadline_str),
                Markup(clean_notes) if clean_notes else _('Khách không bắt máy lần 1'),
            )

            bill_info = f" - Mã Bill: {rec.pos_reference}" if rec.pos_reference else ""
            summary_text = _("📞 [GỌI LẠI LẦN 2]%s Cuộc gọi Cứu vãn Khách hàng - Lần 1 chưa nhấc máy") % bill_info

            first_act_id = False
            for mgr in target_managers:
                new_act = rec.with_context(
                    skip_fnb_call_limit=True,
                    mail_activity_quick_update=True,
                    mail_auto_subscribe_no_notify=True,
                ).activity_schedule(
                    'mail.mail_activity_data_call',
                    user_id=mgr.id,
                    date_deadline=deadline_date,
                    summary=summary_text,
                    note=note_html,
                )
                if not first_act_id:
                    first_act_id = new_act.id

            super(CRMFNBTicket, rec).write({
                'callback_deadline': next_deadline_dt,
                'callback_activity_id': first_act_id,
            })

    def _cleanup_archived_ticket_activities(self):
        """Dọn dẹp sạch sẽ toàn bộ hoạt động (mail.activity) khi vé được lưu trữ."""
        activities = self.env['mail.activity'].sudo().search([
            ('res_model', '=', 'crm.fnb.ticket'),
            ('res_id', 'in', self.ids),
        ])
        if activities:
            activities.unlink()

    def action_archive(self):
        for rec in self:
            if not (self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or
                    self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')):
                raise exceptions.UserError(
                    _("Hành động bị từ chối! Bạn không có quyền lưu trữ trực tiếp. Vui lòng sử dụng tính năng Yêu cầu Lưu trữ (Archive Request)."))
        res = super(CRMFNBTicket, self).action_archive()
        self._cleanup_archived_ticket_activities()
        return res

    def action_unarchive(self):
        for rec in self:
            if not (self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or
                    self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')):
                raise exceptions.UserError(
                    _("Hành động bị từ chối! Bạn không có quyền lưu trữ trực tiếp. Vui lòng sử dụng tính năng Yêu cầu Lưu trữ (Archive Request)."))
        return super(CRMFNBTicket, self).action_unarchive()

    def action_request_archive_popup(self):
        """Mở form popup và chặn spam (Check 1) kèm kiểm tra phân quyền & giai đoạn tiếp nhận (Issue L24)"""
        self.ensure_one()
        is_om_or_admin = self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')
        is_bm = self.env.user.has_group('crm_fnb_customer_care.group_fnb_bm')
        is_cskh = self.env.user.has_group('crm_fnb_customer_care.group_fnb_cskh')

        if not (is_om_or_admin or is_bm or is_cskh):
            raise exceptions.UserError(_("Bạn không có quyền thực hiện yêu cầu lưu trữ cho vé sự cố này!"))

        # Issue L24: Ràng buộc an toàn cho Quản lý Chi nhánh (BM)
        if is_bm and not is_om_or_admin:
            if self.branch_id and self.env.user not in self.branch_id.manager_ids:
                raise exceptions.UserError(_("Quản lý chi nhánh chỉ được phép yêu cầu lưu trữ cho các vé thuộc chi nhánh do mình phụ trách!"))
            # Chặn BM xin lưu trữ vé 'new' chưa được tiếp nhận (chống ém nhẹm sự cố)
            if self.stage_code == 'new':
                raise exceptions.UserError(_("Vé đang ở trạng thái 'Mới' chưa được tiếp nhận xử lý. Quản lý chi nhánh vui lòng bấm 'Tiếp nhận sự cố' và ghi nhận phương án trước khi xin lưu trữ!"))

        if self.is_archive_requested:
            raise exceptions.UserError(
                _("Ticket này ĐÃ CÓ yêu cầu lưu trữ đang chờ duyệt. Vui lòng không gửi trùng lặp!"))

        # Check xem có phiếu đã submitted đang chờ duyệt không
        submitted_request = self.env['crm.fnb.archive.request'].search([
            ('ticket_id', '=', self.id),
            ('state', '=', 'submitted')
        ], limit=1)
        if submitted_request:
            raise exceptions.UserError(
                _("Đang có một phiếu yêu cầu lưu trữ đang chờ duyệt (%s) cho Ticket này. Vui lòng kiểm tra lại!") % submitted_request.name)

        # Smart UX: Nếu đã có một phiếu Nháp (draft) trước đó, tự động mở lại đúng phiếu Nháp để tiếp tục xử lý / gửi duyệt / hủy
        draft_request = self.env['crm.fnb.archive.request'].search([
            ('ticket_id', '=', self.id),
            ('state', '=', 'draft')
        ], limit=1)
        if draft_request:
            return {
                'name': _('Yêu Cầu Lưu Trữ (Bản Nháp: %s)') % draft_request.name,
                'type': 'ir.actions.act_window',
                'res_model': 'crm.fnb.archive.request',
                'res_id': draft_request.id,
                'view_mode': 'form',
                'target': 'new',
                'context': {'default_ticket_id': self.id}
            }

        return {
            'name': _('Tạo Yêu Cầu Archive'),
            'type': 'ir.actions.act_window',
            'res_model': 'crm.fnb.archive.request',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_ticket_id': self.id}
        }

    def action_direct_archive_by_om(self):
        """Hành động lưu trữ trực tiếp (Bypass) cho Quản lý / Admin"""
        user_name = self.env.user.name or _('Quản lý vận hành')
        for rec in self:
            rec.active = False
            rec.is_archive_requested = False
            # Issue L22: Chuyển callback_status sang archived và hủy cờ recovery_needed
            rec.callback_status = 'archived'
            rec.is_recovery_needed = False
            rec.message_post(
                body=f"{user_name} đã trực tiếp Lưu trữ (Archive) Ticket này.")

            pending_requests = self.env['crm.fnb.archive.request'].search([
                ('ticket_id', '=', rec.id),
                ('state', 'in', ['draft', 'submitted'])
            ])
            for req in pending_requests:
                req.state = 'rejected'
                req.message_post(
                    body="Phiếu bị hủy tự động vì Quản lý đã Bypass lưu trữ Ticket.")
        self._cleanup_archived_ticket_activities()

    @api.model
    def get_pos_quick_ticket_data(self, pos_config_id=False, partner_id=False):
        """Lấy danh mục loại sự cố, chi nhánh và thông tin khách hàng cho giao diện POS"""
        ticket_types = self.sudo().env['crm.fnb.ticket.type'].search_read(
            [], ['id', 'name', 'sla_hours'], order='name asc'
        )
        branch_data = {}
        if pos_config_id:
            config = self.sudo().env['pos.config'].browse(pos_config_id)
            if config.exists() and config.fnb_branch_id:
                branch_data = {
                    'id': config.fnb_branch_id.id,
                    'name': config.fnb_branch_id.name,
                }
        if not branch_data:
            first_branch = self.sudo().env['fnb.branch'].search([], limit=1)
            if first_branch:
                branch_data = {
                    'id': first_branch.id,
                    'name': first_branch.name,
                }

        partner_info = False
        if partner_id:
            partner = self.sudo().env['res.partner'].browse(partner_id)
            if partner.exists():
                is_vip = bool(
                    partner.fnb_customer_segment and partner.fnb_customer_segment.is_top_tier()
                )
                partner_info = {
                    'id': partner.id,
                    'name': partner.name,
                    'phone': partner.phone or '',
                    'is_vip': is_vip,
                    'tier_name': partner.fnb_customer_segment.name if partner.fnb_customer_segment else '',
                    'tier_ribbon_theme': partner.tier_ribbon_theme or '',
                }

        return {
            'ticket_types': ticket_types,
            'branch': branch_data,
            'partner_info': partner_info,
        }

    @api.model
    def create_ticket_from_pos(self, vals):
        """Tạo ticket nhanh từ phiên bán hàng POS thông qua Cổng An Toàn (Safe Gateway)"""
        name = (vals.get('name') or '').strip()
        if not name:
            raise exceptions.UserError(_('Vui lòng nhập tóm tắt sự cố / yêu cầu!'))
        ticket_type_id = vals.get('ticket_type_id')
        if not ticket_type_id:
            raise exceptions.UserError(_('Vui lòng chọn loại sự cố!'))

        branch_id = vals.get('branch_id')
        pos_config_id = vals.get('pos_config_id')
        pos_order_id = vals.get('pos_order_id')
        pos_order = None
        target_order = None
        refund_note = ""

        if pos_order_id:
            found_order = self.sudo().env['pos.order'].browse(pos_order_id)
            if found_order.exists():
                pos_order = found_order
                target_order = pos_order

                # Kiểm tra nếu đây là Đơn Hoàn Tiền (is_refund, amount_total <= 0, hoặc có refunded_order_id)
                is_refund = (
                    pos_order.is_refund
                    or pos_order.amount_total <= 0
                    or bool(pos_order.refunded_order_id)
                    or bool(pos_order.lines.refunded_orderline_id)
                )

                if is_refund:
                    orig_order = pos_order.refunded_order_id
                    if not orig_order:
                        orig_order = next(iter(pos_order.lines.refunded_orderline_id.order_id), None)

                    if orig_order and orig_order.exists():
                        target_order = orig_order
                        refund_note = (
                            f"<br/>• ⚠️ <b>Báo cáo từ Đơn Hoàn Tiền</b>: Nhân viên báo sự cố từ hóa đơn hoàn tiền "
                            f"<b>{html.escape(pos_order.pos_reference or pos_order.name or '')}</b> "
                            f"(Số tiền hoàn: <b>{abs(pos_order.amount_total):,.0f} đ</b>). "
                            f"Hệ thống đã tự động liên kết giải trình về <b>Hóa đơn gốc {html.escape(orig_order.pos_reference or orig_order.name or '')}</b>."
                        )
                    else:
                        refund_note = (
                            f"<br/>• ⚠️ <b>Hóa đơn Hoàn Tiền</b>: {html.escape(pos_order.pos_reference or pos_order.name or '')} "
                            f"(Số tiền hoàn: <b>{abs(pos_order.amount_total):,.0f} đ</b>)."
                        )

                if not branch_id and target_order.fnb_branch_id:
                    branch_id = target_order.fnb_branch_id.id
                if not vals.get('partner_id') and target_order.partner_id:
                    vals['partner_id'] = target_order.partner_id.id

        if not branch_id and pos_config_id:
            config = self.sudo().env['pos.config'].browse(pos_config_id)
            if config.exists() and config.fnb_branch_id:
                branch_id = config.fnb_branch_id.id

        if not branch_id:
            first_branch = self.sudo().env['fnb.branch'].search([], limit=1)
            branch_id = first_branch.id if first_branch else False

        reporter_user = self.env.user

        ticket_vals = {
            'name': name,
            'partner_id': vals.get('partner_id') or False,
            'partner_name': vals.get('partner_name') or (_('Khách tại quầy POS') if not vals.get('partner_id') else False),
            'ticket_type_id': int(ticket_type_id),
            'branch_id': branch_id,
            'pos_order_id': target_order.id if target_order else False,
            'pos_reference': (target_order.pos_reference or target_order.name) if target_order else vals.get('pos_reference', False),
            'priority': str(vals.get('priority', '0')),
            'description': f"<p>{vals.get('description')}</p>" if vals.get('description') else False,
            'source': 'pos',
        }
        # Tạo vé với quyền hệ thống (sudo) để thu ngân không cần quyền read/write trực tiếp trên model vé
        ticket = self.sudo().create(ticket_vals)

        # Liên kết 2 chiều ngược lại với pos.order (cả đơn gốc lẫn đơn hoàn tiền)
        if target_order:
            target_order.sudo().write({'fnb_ticket_id': ticket.id})
        if pos_order and pos_order != target_order:
            pos_order.sudo().write({'fnb_ticket_id': ticket.id})

        cskh_name = ticket.cskh_id.name if ticket.cskh_id else _('Tổng đài CSKH')
        bm_name = ticket.user_id.name if ticket.user_id else _('Quản lý chi nhánh')

        order_info = ""
        if target_order:
            order_info = f"<br/>• Hóa đơn POS liên kết: <b>{html.escape(target_order.pos_reference or target_order.name or '')}</b>"
            if target_order.lines:
                items_str = ", ".join([f"{int(l.qty) if l.qty.is_integer() else l.qty}x {l.product_id.display_name}" for l in target_order.lines])
                order_info += f"<br/>• Món ăn trong đơn: <i>{html.escape(items_str)}</i>"
        if refund_note:
            order_info += refund_note

        # Ghi log lịch sử trao đổi ghi nhận chính xác tên thu ngân tạo vé và thông tin đơn hàng
        ticket.sudo().message_post(
            body=Markup(_(
                "Vé sự cố <b>%s</b> được gửi nhanh từ <b>Giao diện bán hàng POS (Tab Orders)</b> bởi nhân viên <b>%s</b>.<br/>"
                "• CSKH phụ trách: <b>%s</b> (Cân bằng tải)<br/>"
                "• Quản lý xử lý: <b>%s</b><br/>"
                "• Chi nhánh: <b>%s</b>%s"
            )) % (
                html.escape(ticket.code or ''),
                html.escape(reporter_user.name or ''),
                html.escape(cskh_name or ''),
                html.escape(bm_name or ''),
                html.escape(ticket.branch_id.name if ticket.branch_id else _('N/A')),
                Markup(order_info),
            ),
            subtype_xmlid='mail.mt_note'
        )

        return {
            'success': True,
            'ticket_id': ticket.id,
            'ticket_code': ticket.code,
            'ticket_name': ticket.display_name,
            'cskh_name': cskh_name,
            'bm_name': bm_name,
            'pos_order_id': pos_order.id if pos_order else False,
        }

    # =========================================================================
    # CƠ CHẾ BỊT KÍN ISSUE L12: LOẠI VÉ QR & TÍNH ĐỘ ƯU TIÊN ĐỘNG (ZERO HARDCODE)
    # =========================================================================
    @api.model
    def _get_or_create_qr_ticket_type(self):
        """
        Lấy hoặc khởi tạo JIT loại vé chuyên biệt cho khảo sát QR.
        Đảm bảo Self-Healing: Không bao giờ crash kể cả khi DB chưa chạy lệnh nâng cấp XML.
        """
        qr_type = self.env.ref('crm_fnb_customer_care.ticket_type_qr_feedback', raise_if_not_found=False)
        if not qr_type:
            # Tìm an toàn theo tên trước để không bị lỗi nếu cột 'code' chưa có trong DB
            qr_type = self.env['crm.fnb.ticket.type'].sudo().search([('name', 'ilike', 'QR')], limit=1)
        if not qr_type:
            vals = {
                'name': 'Đánh giá Trải nghiệm qua Mã QR (Chờ phân loại)',
                'sequence': 5,
                'sla_hours': 24.0,
                'incident_severity_weight': 1.25,
                'action_on_close': 'none',
                'description': 'Vé sự cố tự động khởi tạo từ khảo sát quét QR của thực khách tại bàn hoặc trên bill POS.',
            }
            try:
                self.env.cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = 'crm_fnb_ticket_type' AND column_name = 'code'")
                if self.env.cr.fetchone():
                    vals['code'] = 'qr_feedback'
            except Exception:
                pass
            qr_type = self.env['crm.fnb.ticket.type'].sudo().create(vals)
        return qr_type

    @api.model
    def _compute_dynamic_priority(self, final_crs, zone_code, sla_hours, partner=None, ticket_type=None):
        """
        Xác định mức độ ưu tiên ('0', '1', '2', '3') hoàn toàn theo biến số và cấu hình động.
        Tôn chỉ: Zero Hardcode (Không check chuỗi text 'VIP', 'VVIP', 'Kim Cương').
        - Trục 1: Biến số Rủi ro DS-CCRE (final_crs, zone_code, sla_hours)
        - Trục 2: Cấu hình Phân hạng Hybrid Tiering (is_top_tier, churn_risk_weight, get_effective_care_tiers)
        - Trục 3: Trọng số Loại vé (incident_severity_weight)
        """
        tier = partner.fnb_customer_segment if (partner and partner.fnb_customer_segment) else False

        # 1. Nhận diện khách hàng thuộc nhóm ưu tiên theo cấu hình động
        is_high_tier_customer = False
        if tier and tier.active:
            effective_care_tiers = self.env['crm.fnb.customer.tier'].get_effective_care_tiers() if hasattr(self.env['crm.fnb.customer.tier'], 'get_effective_care_tiers') else self.env['crm.fnb.customer.tier']
            if tier in effective_care_tiers:
                is_high_tier_customer = True
            elif tier.is_top_tier():
                is_high_tier_customer = True
            elif (tier.churn_risk_weight or 1.0) >= 1.25:
                is_high_tier_customer = True

        # 2. Đặc quyền hạng: Nếu khách thuộc nhóm ưu tiên gặp sự cố -> Cưỡng chế tối thiểu Mức 2 (Cao) hoặc 3 (Khẩn cấp)
        if is_high_tier_customer:
            if zone_code in ('ZONE_CRITICAL', 'ZONE_WARNING') or (final_crs or 0.0) >= 50.0:
                return '3'  # 🚨 3 sao Khẩn cấp
            return '2'      # ⚠️ 2 sao Cao

        # 3. Khách hàng thông thường / Vãng lai: Phân cấp chuẩn mực theo SLA và rủi ro DS-CCRE
        crs_val = float(final_crs or 0.0)
        if sla_hours == 12 or crs_val >= 80.0:
            return '3'  # 🚨 3 sao Khẩn cấp (SLA 12H khẩn cấp, CRS >= 80 hoặc CSAT 1★)
        elif zone_code == 'ZONE_CRITICAL' or crs_val >= 60.0:
            return '2'  # ⚠️ 2 sao Cao (SLA 24H tiêu chuẩn, CSAT 2★ hoặc CRS 60 - 79)
        elif zone_code == 'ZONE_WARNING' or crs_val >= 40.0:
            return '1'  # 🟡 1 sao Bình thường (CSAT 3★ bất mãn ngầm CRS 40 - 59)

        return '0'      # ⚪ 0 sao Thấp (Dưới 40)


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    def _is_fnb_ticket_call(self):
        self.ensure_one()
        return bool(
            self.res_model == 'crm.fnb.ticket'
            and self.res_id
            and (
                self.activity_type_id.category == 'phonecall'
                or 'hẹn' in (self.summary or '').lower()
            )
        )

    @api.model
    def _validate_and_lock_fnb_ticket_call(self, ticket, deadline):
        if not ticket or not ticket.exists() or not deadline:
            return
        deadline_date = fields.Date.to_date(deadline)
        today = ticket._get_vn_today()
        max_grace = today + timedelta(days=1)
        skip_limit = bool(self.env.context.get('skip_fnb_call_limit'))

        if ticket.grace_call_deadline:
            if deadline_date > ticket.grace_call_deadline and not skip_limit:
                raise exceptions.ValidationError(_(
                    "Kỷ luật SLA (Chống dời lịch hẹn liên tục): Vé '%s' đã sử dụng quyền dời lịch hẹn 01 lần duy nhất "
                    "(Hạn chót cuộc hẹn: %s). Bạn không thể đặt hoặc dời lịch hẹn sang ngày %s để né cảnh báo leo thang OM!",
                    ticket.display_name,
                    ticket.grace_call_deadline.strftime('%d/%m/%Y'),
                    deadline_date.strftime('%d/%m/%Y'),
                ))
        else:
            if deadline_date > max_grace and not skip_limit:
                raise exceptions.ValidationError(_(
                    "Kỷ luật SLA: Lịch hẹn gọi khách chỉ được phép đặt tối đa đến hết ngày mai (%s). "
                    "Không thể hẹn xa hơn để trì hoãn xử lý!",
                    max_grace.strftime('%d/%m/%Y'),
                ))
            locked_date = deadline_date if skip_limit else (min(deadline_date, max_grace) if deadline_date >= today else deadline_date)
            super(CRMFNBTicket, ticket).write({'grace_call_deadline': locked_date})

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            res_model = vals.get('res_model')
            if not res_model and vals.get('res_model_id'):
                res_model = self.env['ir.model'].sudo().browse(vals['res_model_id']).model
            if res_model == 'crm.fnb.ticket' and vals.get('res_id'):
                act_type = self.env['mail.activity.type'].browse(vals['activity_type_id']) if vals.get('activity_type_id') else self.env['mail.activity.type']
                summary = vals.get('summary') or ''
                if (act_type and act_type.category == 'phonecall') or 'hẹn' in summary.lower():
                    ticket = self.env['crm.fnb.ticket'].sudo().browse(vals['res_id'])
                    deadline = vals.get('date_deadline') or ticket._get_vn_today()
                    self._validate_and_lock_fnb_ticket_call(ticket, deadline)
        return super().create(vals_list)

    def write(self, vals):
        if {'date_deadline', 'activity_type_id', 'summary'}.intersection(vals.keys()):
            for act in self:
                if act.res_model != 'crm.fnb.ticket' or not act.res_id:
                    continue
                new_type = self.env['mail.activity.type'].browse(vals['activity_type_id']) if 'activity_type_id' in vals else act.activity_type_id
                new_summary = vals.get('summary', act.summary) or ''
                is_call = bool((new_type and new_type.category == 'phonecall') or 'hẹn' in new_summary.lower())
                if is_call:
                    ticket = self.env['crm.fnb.ticket'].sudo().browse(act.res_id)
                    new_deadline = vals.get('date_deadline', act.date_deadline)
                    self._validate_and_lock_fnb_ticket_call(ticket, new_deadline)
        return super().write(vals)
