# -*- coding: utf-8 -*-
from datetime import datetime, time, timedelta
import pytz
from markupsafe import Markup
from odoo import api, fields, models, exceptions, _


class CRMFNBKPITarget(models.Model):
    _name = 'crm.fnb.kpi.target'
    _description = 'Mục Tiêu & Báo Cáo KPI CSKH F&B'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'is_global desc, date_from desc, id desc'

    name = fields.Char(
        string='Tên Chỉ Tiêu KPI', required=True, tracking=True,
        help='Ví dụ: CSAT Q4/2026 Chi nhánh Quận 1, NPS Toàn Chuỗi Tháng 10/2026'
    )
    kpi_metric = fields.Selection([
        ('csat_avg', 'Điểm Hài Lòng Trung Bình (CSAT Avg - Thang 5★)'),
        ('nps', 'Chỉ Số Khách Hàng Thiện Cảm (NPS - Thang điểm -100 đến +100)'),
        ('recovery_rate', 'Tỷ Lệ Cứu Vãn Khách Hàng Thành Công (Recovery Rate %)'),
        ('sla_compliance', 'Tỷ Lệ Tuân Thủ SLA Giải Quyết (SLA Compliance %)'),
        ('mttr_hours', 'Thời Gian Xử Lý Trung Bình (MTTR - Giờ)'),
        ('net_revenue', 'Doanh Thu Ròng POS (Net Revenue - VNĐ)'),
        ('aov', 'Giá Trị Trung Bình Đơn (AOV - VNĐ/Đơn)'),
    ], string='Chỉ Số KPI', required=True, default='csat_avg', tracking=True)

    period_type = fields.Selection([
        ('monthly', 'Theo Tháng'),
        ('quarterly', 'Theo Quý'),
        ('yearly', 'Theo Năm'),
        ('custom', 'Tùy Chỉnh Khoảng Thời Gian'),
    ], string='Chu Kỳ Đánh Giá', required=True, default='monthly', tracking=True)

    date_from = fields.Date(
        string='Từ Ngày', required=True, default=fields.Date.context_today, tracking=True)
    date_to = fields.Date(
        string='Đến Ngày', required=True, tracking=True)
    grace_days = fields.Integer(
        string='Thời Hạn Đối Soát Sau Kỳ (Ngày)', default=5, required=True, tracking=True,
        help='Số ngày sau khi kỳ kết thúc (date_to) cho phép OM cập nhật lại số liệu trước khi khóa cứng vĩnh viễn.'
    )
    lock_date = fields.Date(
        string='Ngày Khóa Vĩnh Viễn', compute='_compute_lock_status', store=True,
        help='Hạn chót cuối cùng cho phép đối soát (date_to + grace_days). Sau ngày này số liệu bị đóng băng bất biến.'
    )
    is_locked = fields.Boolean(
        string='Đã Khóa Vĩnh Viễn', compute='_compute_lock_status', store=True, index=True,
        help='Đánh dấu KPI này đã hết thời hạn đối soát và bị khóa vĩnh viễn không thể cập nhật.'
    )
    lock_status = fields.Selection([
        ('open', 'Đang Mở'),
        ('locked', 'Đã Khóa'),
    ], string='Khóa Vĩnh Viễn', compute='_compute_lock_status', store=True, index=True,
       help="Trạng thái khóa sổ đối soát: 'Đã Khóa' nếu đã hết thời hạn đối soát sau kỳ, ngược lại 'Đang Mở'.")

    branch_id = fields.Many2one(
        'fnb.branch', string='Chi Nhánh Áp Dụng', tracking=True,
        help='Để trống nếu mục tiêu áp dụng chung cho Toàn Chuỗi / Toàn Hệ Thống.'
    )
    is_global = fields.Boolean(
        string='Mục Tiêu Toàn Chuỗi', compute='_compute_is_global', store=True,
        help='Đánh dấu mục tiêu cấp toàn hệ thống (không gán riêng cho chi nhánh nào).'
    )
    is_period_ended = fields.Boolean(
        string='Đã Hết Chu Kỳ', compute='_compute_period_status',
        help='Xác định kỳ đánh giá đã qua thời hạn date_to hay chưa.'
    )
    responsible_id = fields.Many2one(
        'res.users', string='Người Phụ Trách', default=lambda self: self.env.user, tracking=True)
    company_id = fields.Many2one(
        'res.company', string='Công Ty', default=lambda self: self.env.company, required=True)

    target_value = fields.Float(
        string='Mục Tiêu (Target)', required=True, digits=(12, 2), tracking=True,
        aggregator='avg',
        help='Mức chỉ số mục tiêu kỳ vọng cần đạt được.'
    )
    min_threshold = fields.Float(
        string='Ngưỡng Báo Động (Warning)', digits=(12, 2), tracking=True,
        aggregator='avg',
        help='Mức tối thiểu (hoặc tối đa đối với MTTR) chấp nhận được trước khi rơi vào Báo động đỏ.'
    )

    actual_value = fields.Float(
        string='Kết Quả Thực Tế (Actual)', compute='_compute_kpi_actuals', store=True, digits=(12, 2),
        aggregator='avg',
        help='Dữ liệu thực tế tổng hợp tự động từ khảo sát và vé sự cố trong kỳ.'
    )
    achievement_rate = fields.Float(
        string='Tỷ Lệ Đạt (%)', compute='_compute_kpi_actuals', store=True, digits=(5, 1),
        aggregator='avg',
        help='Tỷ lệ hoàn thành so với mục tiêu (100% là đạt chỉ tiêu).'
    )
    is_overachieved = fields.Boolean(
        string='Vượt Chỉ Tiêu', compute='_compute_kpi_actuals', store=True,
        help='Đánh dấu khi tỷ lệ hoàn thành đạt hoặc vượt 100% mục tiêu.'
    )
    achievement_rate_bar = fields.Float(
        string='Tiến Độ Thanh (%)', compute='_compute_kpi_actuals', store=True, digits=(5, 1),
        aggregator='avg',
        help='Tiến độ chuẩn hóa tối đa 100% cho widget thanh tiến độ.'
    )
    state = fields.Selection([
        ('draft', 'Dự Thảo'),
        ('in_progress', 'Đang Theo Dõi'),
        ('achieved', 'Đạt Mục Tiêu'),
        ('warning', 'Cảnh Báo'),
        ('failed', 'Không Đạt'),
        ('closed', 'Đã Đóng Kỳ'),
    ], string='Trạng Thái Đạt', compute='_compute_kpi_actuals', store=True, default='draft', tracking=True)

    notes = fields.Text(string='Ghi Chú & Kế Hoạch Hành Động')
    color = fields.Integer(string='Color Index', compute='_compute_kpi_actuals', store=True)
    unit_display = fields.Char(string='Đơn Vị', compute='_compute_unit_display')

    @api.depends('branch_id')
    def _compute_is_global(self):
        for rec in self:
            rec.is_global = not bool(rec.branch_id)

    @api.depends('date_to')
    def _compute_period_status(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.is_period_ended = bool(rec.date_to and rec.date_to < today)

    @api.depends('date_to', 'grace_days')
    def _compute_lock_status(self):
        from datetime import timedelta
        today = fields.Date.context_today(self)
        for rec in self:
            if rec.date_to:
                lock_dt = rec.date_to + timedelta(days=rec.grace_days or 0)
                rec.lock_date = lock_dt
                is_locked = bool(today > lock_dt)
                rec.is_locked = is_locked
                rec.lock_status = 'locked' if is_locked else 'open'
            else:
                rec.lock_date = False
                rec.is_locked = False
                rec.lock_status = 'open'

    @api.depends('kpi_metric')
    def _compute_unit_display(self):
        unit_map = {
            'csat_avg': '⭐ / 5.0',
            'nps': 'Điểm (-100 đến +100)',
            'recovery_rate': '%',
            'sla_compliance': '%',
            'mttr_hours': 'Giờ',
            'net_revenue': 'VNĐ',
            'aov': 'VNĐ/Đơn',
        }
        for rec in self:
            rec.unit_display = unit_map.get(rec.kpi_metric, '')

    @api.model
    def _local_dates_to_utc_range(self, date_from, date_to, tz_name='Asia/Ho_Chi_Minh'):
        """Chuyển đổi khoảng ngày địa phương [date_from, date_to] (inclusive) sang
        khoảng naive UTC half-open [dt_utc_start, dt_utc_end_excl) dùng cho PostgreSQL.
        """
        if isinstance(date_from, str):
            date_from = fields.Date.from_string(date_from)
        if isinstance(date_to, str):
            date_to = fields.Date.from_string(date_to)
        try:
            tz = pytz.timezone(tz_name or 'Asia/Ho_Chi_Minh')
        except Exception:
            tz = pytz.timezone('Asia/Ho_Chi_Minh')
        local_start = tz.localize(datetime.combine(date_from, time.min))
        local_end_excl = tz.localize(datetime.combine(date_to + timedelta(days=1), time.min))
        utc_start = local_start.astimezone(pytz.utc).replace(tzinfo=None)
        utc_end_excl = local_end_excl.astimezone(pytz.utc).replace(tzinfo=None)
        return utc_start, utc_end_excl

    @api.depends('kpi_metric', 'date_from', 'date_to', 'branch_id', 'target_value', 'min_threshold')
    def _compute_kpi_actuals(self):
        for rec in self:
            if not rec.date_from or not rec.date_to:
                rec.actual_value = 0.0
                rec.achievement_rate = 0.0
                rec.is_overachieved = False
                rec.achievement_rate_bar = 0.0
                rec.state = 'draft'
                rec.color = 0
                continue

            dt_from = datetime.combine(rec.date_from, time.min)
            dt_to = datetime.combine(rec.date_to, time.max)
            branch = rec.branch_id

            actual = 0.0
            rate = 0.0
            st = 'in_progress'
            col = 4  # Blue

            if rec.kpi_metric == 'csat_avg':
                domain = [
                    ('state', '=', 'completed'),
                    ('create_date', '>=', dt_from),
                    ('create_date', '<=', dt_to),
                ]
                if branch:
                    domain.append(('branch_id', '=', branch.id))
                surveys = self.env['crm.fnb.survey.response'].sudo().search(domain)
                if surveys:
                    scores = [int(s.csat_score) for s in surveys if s.csat_score]
                    actual = round(sum(scores) / len(scores), 2) if scores else 0.0
                rate = round((actual / rec.target_value) * 100.0, 1) if rec.target_value > 0 else 0.0
                if actual >= rec.target_value:
                    st, col = 'achieved', 10  # Green
                elif rec.min_threshold and actual >= rec.min_threshold:
                    st, col = 'warning', 2   # Orange
                elif actual > 0 or surveys:
                    st, col = 'failed', 1    # Red

            elif rec.kpi_metric == 'nps':
                domain = [
                    ('state', '=', 'completed'),
                    ('create_date', '>=', dt_from),
                    ('create_date', '<=', dt_to),
                ]
                if branch:
                    domain.append(('branch_id', '=', branch.id))
                surveys = self.env['crm.fnb.survey.response'].sudo().search(domain)
                nps_surveys = [s for s in surveys if s.nps_score is not False]
                if nps_surveys:
                    promoters = sum(1 for s in nps_surveys if s.nps_score >= 9)
                    detractors = sum(1 for s in nps_surveys if s.nps_score <= 6)
                    actual = round(((promoters - detractors) / len(nps_surveys)) * 100.0, 1)
                    # Chuẩn hóa tịnh tiến trục +100 điểm từ đáy khủng hoảng (-100)
                    target_norm = rec.target_value + 100.0
                    actual_norm = actual + 100.0
                    rate = round((actual_norm / target_norm) * 100.0, 1) if target_norm > 0 else (100.0 if actual >= rec.target_value else 0.0)
                else:
                    actual = 0.0
                    rate = 0.0

                if actual >= rec.target_value and nps_surveys:
                    st, col = 'achieved', 10
                elif rec.min_threshold and actual >= rec.min_threshold and nps_surveys:
                    st, col = 'warning', 2
                elif nps_surveys:
                    st, col = 'failed', 1

            elif rec.kpi_metric == 'recovery_rate':
                domain = [
                    ('is_recovery_needed', '=', True),
                    ('callback_status', 'in', ('recovered', 'failed', 'unreachable')),
                    ('write_date', '>=', dt_from),
                    ('write_date', '<=', dt_to),
                ]
                if branch:
                    domain.append(('branch_id', '=', branch.id))
                tickets = self.env['crm.fnb.ticket'].sudo().search(domain)
                if tickets:
                    recovered = sum(1 for t in tickets if t.callback_status == 'recovered')
                    actual = round((recovered / len(tickets)) * 100.0, 1)
                rate = round((actual / rec.target_value) * 100.0, 1) if rec.target_value > 0 else 0.0
                if actual >= rec.target_value:
                    st, col = 'achieved', 10
                elif rec.min_threshold and actual >= rec.min_threshold:
                    st, col = 'warning', 2
                elif tickets:
                    st, col = 'failed', 1

            elif rec.kpi_metric == 'sla_compliance':
                domain = [
                    ('close_date', '!=', False),
                    ('close_date', '>=', dt_from),
                    ('close_date', '<=', dt_to),
                ]
                if branch:
                    domain.append(('branch_id', '=', branch.id))
                tickets = self.env['crm.fnb.ticket'].sudo().search(domain)
                if tickets:
                    on_time = sum(1 for t in tickets if (not t.sla_deadline or t.close_date <= t.sla_deadline))
                    actual = round((on_time / len(tickets)) * 100.0, 1)
                rate = round((actual / rec.target_value) * 100.0, 1) if rec.target_value > 0 else 0.0
                if actual >= rec.target_value:
                    st, col = 'achieved', 10
                elif rec.min_threshold and actual >= rec.min_threshold:
                    st, col = 'warning', 2
                elif tickets:
                    st, col = 'failed', 1

            elif rec.kpi_metric == 'mttr_hours':
                # Với MTTR: Càng thấp càng tốt (thời gian giải quyết càng nhanh càng tốt)
                domain = [
                    ('close_date', '!=', False),
                    ('close_date', '>=', dt_from),
                    ('close_date', '<=', dt_to),
                ]
                if branch:
                    domain.append(('branch_id', '=', branch.id))
                tickets = self.env['crm.fnb.ticket'].sudo().search(domain)
                durations = []
                for t in tickets:
                    if t.create_date and t.close_date:
                        hrs = (t.close_date - t.create_date).total_seconds() / 3600.0
                        durations.append(hrs)
                if durations:
                    actual = round(sum(durations) / len(durations), 1)
                if actual > 0 and rec.target_value > 0:
                    rate = round((rec.target_value / actual) * 100.0, 1)
                else:
                    rate = 100.0 if (actual == 0 and tickets) else 0.0

                if actual > 0:
                    if actual <= rec.target_value:
                        st, col = 'achieved', 10
                    elif rec.min_threshold and actual <= rec.min_threshold:
                        st, col = 'warning', 2
                    else:
                        st, col = 'failed', 1

            elif rec.kpi_metric in ('net_revenue', 'aov'):
                tz_name = self.env.context.get('tz') or self.env.user.tz or 'Asia/Ho_Chi_Minh'
                dt_utc_start, dt_utc_end_excl = self._local_dates_to_utc_range(
                    rec.date_from, rec.date_to, tz_name
                )
                domain = [
                    ('state', 'in', ('paid', 'done', 'invoiced')),
                    ('date_order', '>=', dt_utc_start),
                    ('date_order', '<', dt_utc_end_excl),
                ]
                if branch:
                    domain.append(('fnb_branch_id', '=', branch.id))
                orders = self.env['pos.order'].sudo().search(domain)
                valid_orders = orders.filtered(
                    lambda o: not o.partner_id or not o.partner_id.is_internal_user
                )
                net_rev = sum(valid_orders.mapped('amount_total'))
                if rec.kpi_metric == 'net_revenue':
                    actual = round(net_rev, 2)
                else:
                    purchase_orders = valid_orders.filtered(
                        lambda o: o.amount_total > 0 and not getattr(o, 'is_refund', False)
                    )
                    actual = round(net_rev / len(purchase_orders), 2) if purchase_orders else 0.0

                rate = round((actual / rec.target_value) * 100.0, 1) if rec.target_value > 0 else 0.0
                if actual >= rec.target_value and rec.target_value > 0:
                    st, col = 'achieved', 10
                elif rec.min_threshold and actual >= rec.min_threshold:
                    st, col = 'warning', 2
                elif valid_orders:
                    st, col = 'failed', 1

            rec.actual_value = actual
            rec.achievement_rate = rate
            rec.is_overachieved = (rate >= 100.0)
            rec.achievement_rate_bar = 100.0 if rate >= 100.0 else max(0.0, rate)

            today = fields.Date.context_today(self)
            is_ended = bool(rec.date_to and rec.date_to < today)

            # Đánh giá trạng thái nhân văn & tâm lý học vận hành F&B:
            # 1. Nếu đạt hoặc vượt mục tiêu (rate >= 100%): Luôn vinh danh 'achieved'
            if rate >= 100.0:
                st, col = 'achieved', 10
            # 2. Nếu kỳ VẪN ĐANG DIỄN RA (chưa hết hạn date_to):
            elif not is_ended:
                # Tuyệt đối không phán xét Chưa Đạt hay Cảnh Báo màu đỏ gây áp lực tâm lý tiêu cực!
                # Số liệu đang tích lũy dần -> trạng thái là Đang theo dõi / Tích lũy (in_progress)
                st, col = 'in_progress', 4
            # 3. Nếu kỳ ĐÃ HẾT HẠN (date_to < today): Chốt sổ đánh giá kết quả kỳ vừa qua
            else:
                is_warning = False
                if rec.kpi_metric == 'mttr_hours':
                    is_warning = bool(rec.min_threshold and actual <= rec.min_threshold)
                else:
                    is_warning = bool(rec.min_threshold and actual >= rec.min_threshold)

                if is_warning:
                    st, col = 'warning', 2   # Vàng cảnh báo kết quả kỳ đã hết
                else:
                    st, col = 'failed', 1    # Đỏ chưa đạt kỳ đã hết

            if rec.state != 'closed':
                rec.state = st
                rec.color = col

    @api.model
    def refresh_kpi_for_event(self, metrics=None, branch_ids=None, dates=None):
        """
        Kích hoạt tính toán lại KPI theo thời gian thực (Real-time Auto-refresh)
        khi có biến động sự kiện (Survey submit, Callback finish, Ticket close).
        """
        if not metrics:
            return False
        if isinstance(metrics, str):
            metrics = [metrics]

        domain = [
            ('kpi_metric', 'in', metrics),
            ('state', '!=', 'closed'),
            ('is_locked', '=', False),  # Tuyệt đối không tự động thay đổi các kỳ đã khóa cứng vĩnh viễn
        ]

        if branch_ids is not None:
            if not isinstance(branch_ids, (list, tuple, set)):
                branch_ids = [branch_ids]
            valid_branches = [b for b in branch_ids if b]
            # Cập nhật KPI của chi nhánh đó VÀ KPI Toàn Chuỗi (branch_id = False)
            domain.append(('branch_id', 'in', valid_branches + [False]))

        if dates:
            if not isinstance(dates, (list, tuple, set)):
                dates = [dates]
            clean_dates = []
            for d in dates:
                if isinstance(d, datetime):
                    clean_dates.append(d.date())
                elif isinstance(d, str):
                    clean_dates.append(fields.Date.from_string(d))
                elif d:
                    clean_dates.append(d)
            if clean_dates:
                d_min = min(clean_dates)
                d_max = max(clean_dates)
                domain.extend([
                    ('date_from', '<=', d_max),
                    ('date_to', '>=', d_min),
                ])

        targets = self.sudo().search(domain)
        if targets:
            targets._compute_kpi_actuals()
        return True

    def action_refresh_actuals(self):
        """Làm mới dữ liệu thực tế và ghi chú Chatter có kiểm soát phân quyền và thời hạn đối soát"""
        today = fields.Date.context_today(self)
        is_om_or_admin = self.env.user.has_group('crm_fnb_customer_care.group_fnb_om') or self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')

        for rec in self:
            rec._compute_lock_status()
            rec._compute_period_status()
            if rec.is_locked:
                raise exceptions.UserError(_("Mục tiêu KPI '%s' đã hết thời hạn đối soát (%s ngày kể từ %s) và đã bị khóa vĩnh viễn!") % (rec.name, rec.grace_days, rec.date_to))
            if rec.is_period_ended and not is_om_or_admin:
                raise exceptions.UserError(_("Kỳ đánh giá của KPI '%s' đã kết thúc. Chỉ Giám đốc Vận hành (OM) mới có quyền cập nhật đối soát lại số liệu trong thời hạn đối soát sau kỳ!") % rec.name)

        self._compute_kpi_actuals()
        for rec in self:
            grace_note = ""
            if rec.is_period_ended:
                remaining_grace = (rec.lock_date - today).days if rec.lock_date else 0
                grace_note = f"<br/>• ⚠️ <i>Thao tác đối soát bổ sung sau kỳ bởi <b>{self.env.user.name}</b> (Còn {max(0, remaining_grace)} ngày trước khi khóa cứng vĩnh viễn vào {rec.lock_date}).</i>"

            rec.message_post(
                body=Markup(_(
                    "🔄 <b>CẬP NHẬT KẾT QUẢ KPI:</b><br/>"
                    "• <b>Chỉ số:</b> %s (%s)<br/>"
                    "• <b>Mục tiêu:</b> %s | <b>Thực tế:</b> %s<br/>"
                    "• <b>Tỷ lệ hoàn thành:</b> %s%%<br/>"
                    "• <b>Trạng thái:</b> %s%s"
                )) % (
                    dict(rec._fields['kpi_metric'].selection).get(rec.kpi_metric),
                    rec.unit_display or '',
                    rec.target_value,
                    rec.actual_value,
                    rec.achievement_rate,
                    dict(rec._fields['state'].selection).get(rec.state),
                    Markup(grace_note),
                ),
                subtype_xmlid='mail.mt_note'
            )
        return True

    @api.model
    def _cron_evaluate_kpi_targets(self):
        """
        Cronjob Hàng Đêm (00:05 AM):
        1. Tự động đánh giá chốt trạng thái (Achieved/Warning/Failed) cho các kỳ KPI đã kết thúc (date_to < today).
        2. Tự động kích hoạt cờ is_locked cho các KPI đã hết thời hạn đối soát (today > lock_date).
        """
        today = fields.Date.context_today(self)
        targets = self.search([
            ('state', '!=', 'closed'),
            ('date_to', '<', today),
        ])
        if targets:
            targets._compute_lock_status()
            targets._compute_period_status()
            targets._compute_kpi_actuals()

    def action_set_in_progress(self):
        self.write({'state': 'in_progress'})

    def action_close_target(self):
        self.write({'state': 'closed'})

    def action_reset_draft(self):
        self.write({'state': 'draft'})

