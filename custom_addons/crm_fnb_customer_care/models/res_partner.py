import html
import logging
import re
from markupsafe import Markup
from odoo import api, fields, models, exceptions, _  # type: ignore

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = 'res.partner'
    _rec_names_search = ['fnb_customer_code', 'name', 'phone', 'email', 'ref']

    # 0. Mã định danh Khách hàng F&B tự sinh (KH-00001)
    fnb_customer_code = fields.Char(
        string='Mã Khách hàng F&B',
        readonly=True,
        copy=False,
        index=True,
        help='Mã định danh tự động của khách hàng trong hệ thống F&B CRM (Vd: KH-00001).'
    )

    @api.model
    def _preview_next_fnb_customer_code(self):
        seq = self.env['ir.sequence'].sudo().search([('code', '=', 'crm.fnb.customer')], limit=1)
        if seq:
            return seq.get_next_char(seq.number_next_actual)
        return 'KH-00001'

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'fnb_customer_code' in fields_list and not res.get('fnb_customer_code'):
            if self.env.context.get('default_is_fnb_customer') or res.get('is_fnb_customer'):
                res['fnb_customer_code'] = self._preview_next_fnb_customer_code()
        return res

    @api.constrains('phone')
    def _check_unique_phone(self):
        """Chặn tạo hoặc cập nhật khách hàng trùng số điện thoại (chuẩn hóa khoảng trắng/dấu gạch)."""
        for partner in self:
            if not partner.phone or not partner.phone.strip():
                continue
            clean_phone = re.sub(r'[\s\-\.]+', '', partner.phone.strip())
            if not clean_phone:
                continue
            candidates = self.sudo().search([
                ('id', '!=', partner.id),
                ('phone', '!=', False),
                ('active', '=', True),
            ])
            duplicate = candidates.filtered(
                lambda p: re.sub(r'[\s\-\.]+', '', (p.phone or '').strip()) == clean_phone
            )
            if duplicate:
                dup_names = ', '.join(duplicate.mapped('name'))
                raise exceptions.ValidationError(
                    _("Số điện thoại '%s' đã được đăng ký cho khách hàng khác (%s). Vui lòng không tạo trùng số điện thoại!")
                    % (partner.phone.strip(), dup_names)
                )

    # 1. Liên kết Khách hàng với Chi nhánh
    fnb_branch_id = fields.Many2one('fnb.branch', string='Chi nhánh Đăng ký',
                                    help='Chi nhánh mà khách hàng này thường xuyên ghé hoặc đăng ký thành viên.')

    # 2. Relation tới bảng pos.order để lấy dữ liệu (đảm bảo hàm compute chạy đúng)
    pos_order_ids = fields.One2many(
        'pos.order', 'partner_id', string='Đơn hàng POS')

    # 3. Các trường thống kê (store=True để tối ưu hiệu suất, không tính lại mỗi lần mở form)
    pos_order_count = fields.Integer(string='Tổng số Đơn POS', compute='_compute_pos_stats', store=True,
                                     help='Tổng số đơn hàng khách đã mua qua hệ thống POS (chỉ tính đơn đã hoàn thành/thanh toán).')
    pos_total_spent = fields.Float(string='Tổng Chi tiêu POS', compute='_compute_pos_stats',
                                   store=True, help='Tổng số tiền khách hàng đã thanh toán thành công qua hệ thống POS.')

    # 4. Phân loại hạng khách hàng (Dynamic Tier)
    def _default_fnb_customer_segment(self):
        # Fallback: Lấy hạng thấp nhất (sequence cao nhất)
        tier = self.env['crm.fnb.customer.tier'].search([], order='sequence desc', limit=1)
        return tier.id if tier else False

    fnb_customer_segment = fields.Many2one(
        'crm.fnb.customer.tier',
        string='Hạng Khách hàng',
        default=_default_fnb_customer_segment,
        help='Hạng thẻ hiện tại của khách hàng. Được tính toán tự động dựa trên tổng chi tiêu và số đơn hàng.'
    )
    fnb_customer_segment_name = fields.Char(
        related='fnb_customer_segment.name', string='Tên Hạng', store=False)
    tier_ribbon_theme = fields.Selection(
        related='fnb_customer_segment.ribbon_theme', string='Màu Ribbon Hạng', readonly=True)
    is_fnb_customer = fields.Boolean(
        string='Là Khách hàng F&B',
        default=False,
        store=True,
        help='Đánh dấu khách hàng thuộc hệ sinh thái F&B (tạo từ F&B CRM, POS hoặc có giao dịch POS).'
    )
    fnb_acquisition_source = fields.Selection([
        ('qr_static', 'QR Tĩnh tại bàn'),
        ('qr_dynamic', 'QR Động Bill POS'),
        ('ticket_close', 'Khảo sát sau đóng vé'),
        ('ticket_walkin', 'Vé sự cố vãng lai'),
        ('pos_cashier', 'Thu ngân POS tạo'),
        ('manual', 'Thủ công / Khác'),
    ], string='Kênh Thu Hút F&B', tracking=True, default='manual',
       help='Kênh mà khách hàng được thu hút và gia nhập hệ sinh thái F&B.')

    # 5. Lịch sử đơn hàng để chạy Cron downgrade
    last_pos_order_date = fields.Datetime(string='Ngày Mua Cuối', compute='_compute_pos_stats', store=True,
                                          help='Thời điểm khách hàng phát sinh giao dịch POS gần nhất. Dùng để xét điều kiện tụt hạng.')

    # Điểm 2.2 & 2.3 (Tab 2 Phase 2): Quản lý Sinh nhật & Cảnh báo rớt hạng
    fnb_birthday = fields.Date(
        string='Ngày Sinh Nhật',
        tracking=True,
        help='Ngày tháng năm sinh của khách hàng dùng để gửi lời chúc và chuẩn bị quà sinh nhật.'
    )
    last_birthday_care_year = fields.Integer(
        string='Năm Chăm Sóc Sinh Nhật Gần Nhất',
        tracking=True,
        help='Năm gần nhất khách hàng đã được gửi thư chúc mừng sinh nhật (chống trùng lặp trong năm).'
    )
    last_downgrade_warning_date = fields.Date(
        string='Ngày Cảnh Báo Rớt Hạng Gần Nhất',
        tracking=True,
        help='Ngày gửi email cảnh báo giữ chân rớt hạng gần nhất (chống gửi lặp trong kỳ).'
    )

    # Điểm 1 (Tab 1 Phase 2): Mốc Nhắc Lịch Năm Đầu & Nguồn Tính Ngày Tham Gia
    fnb_join_date = fields.Date(
        string='Ngày Tham Gia Đầu Tiên',
        compute='_compute_fnb_join_date',
        inverse='_inverse_fnb_join_date',
        store=True,
        readonly=False,
        help='Ngày phát sinh đơn hàng POS đầu tiên hoặc ngày tạo hồ sơ/nhập liệu ban đầu của khách hàng.'
    )
    last_milestone_care_day = fields.Integer(
        string='Mốc Kỷ Niệm Gần Nhất',
        default=0,
        help='Mốc số ngày (30, 180, 365) đã được ghi nhận chăm sóc kỷ niệm năm đầu.'
    )

    # Issue L15: Cờ Chăm Sóc Ngầm Khách VIP (VIP Silent Care)
    fnb_vip_silent_care = fields.Boolean(
        string='Cần Chăm Sóc Ngầm (VIP Silent Care)',
        default=False,
        tracking=True,
        help='Bật tự động khi khách VIP đánh giá trung tính (CSAT 3★, NPS 7-8). Quản lý đón tiếp và chăm sóc trực tiếp tại quán ở lần ghé tiếp theo, không gọi điện làm phiền.'
    )
    fnb_vip_silent_care_date = fields.Date(
        string='Ngày Kích Hoạt Silent Care',
        readonly=True,
        tracking=True,
        help='Ngày kích hoạt chế độ chăm sóc ngầm cho khách VIP.'
    )

    # 6. Nhận diện Nhân viên nội bộ (Lá chắn thép POS)
    is_internal_user = fields.Boolean(
        string='Là Nhân viên nội bộ',
        compute='_compute_is_internal_user',
        store=True,
        compute_sudo=True,
        help='Đánh dấu contact là tài khoản User nội bộ (Admin, CSKH, BM, OM, Thu ngân) để loại trừ khỏi danh sách Khách hàng POS.'
    )

    @api.depends('user_ids.share')
    def _compute_is_internal_user(self):
        for partner in self:
            partner.is_internal_user = bool(
                partner.user_ids and any(not u.share for u in partner.user_ids)
            )

    @api.model
    def _load_pos_data_fields(self, config):
        """Nạp thêm thông tin Hạng khách hàng F&B, màu Badge, VIP Silent Care và cờ nhận diện nhân viên xuống POS Frontend"""
        fields_list = super()._load_pos_data_fields(config)
        return fields_list + [
            'fnb_customer_code',
            'fnb_customer_segment_name',
            'tier_ribbon_theme',
            'fnb_vip_silent_care',
            'is_fnb_customer',
            'is_internal_user',
            'pos_order_count',
            'pos_total_spent',
        ]

    @api.model
    def _load_pos_data_domain(self, data, config):
        """Chỉ nạp khách hàng cá nhân hoặc Công ty F&B vào bộ nhớ POS ban đầu, loại trừ Nhân viên nội bộ"""
        from odoo.fields import Domain
        domain = super()._load_pos_data_domain(data, config)
        customer_filter = [
            '|', ('is_company', '=', False), ('is_fnb_customer', '=', True),
            '|', ('user_ids', '=', False), ('user_ids.share', '=', True),
        ]
        return Domain.AND([domain, customer_filter])

    @api.model
    def get_new_partner(self, config_id, domain, offset):
        """Loại trừ Nhân viên nội bộ và Công ty không thuộc F&B khi tìm kiếm / đồng bộ khách hàng trên POS.
        Luôn truyền domain dạng list chuẩn cho super().get_new_partner (tránh TypeError trên DomainAnd ở Odoo 19).
        """
        from odoo.fields import Domain
        customer_filter = [
            '|', ('is_company', '=', False), ('is_fnb_customer', '=', True),
            '|', ('user_ids', '=', False), ('user_ids.share', '=', True),
        ]
        if not domain:
            return super().get_new_partner(config_id, [], offset)
        combined_domain = list(Domain.AND([domain, customer_filter]))
        return super().get_new_partner(config_id, combined_domain, offset)

    @api.depends('pos_order_ids.state', 'pos_order_ids.amount_total', 'pos_order_ids.date_order')
    def _compute_pos_stats(self):
        """Tính tổng số đơn và tổng chi tiêu từ các đơn POS đã thanh toán/hoàn thành.
        - pos_order_count: CHỈ đếm các đơn mua hàng thực sự (amount_total > 0, loại trừ đơn hoàn tiền).
        - pos_total_spent: Tính trên toàn bộ đơn (để đơn hoàn tiền khấu trừ chi tiêu chính xác).
        - last_pos_order_date: Chỉ lấy từ đơn mua dương tiền để không làm reset hạn giáng hạng.
        """
        for partner in self:
            all_paid_orders = partner.pos_order_ids.filtered(
                lambda o: o.state in ['paid', 'done', 'invoiced'])
            purchase_orders = all_paid_orders.filtered(
                lambda o: o.amount_total > 0 and not getattr(o, 'is_refund', False) and not getattr(o, 'refunded_order_id', False))
            partner.pos_order_count = len(purchase_orders)
            partner.pos_total_spent = sum(all_paid_orders.mapped('amount_total'))
            if purchase_orders:
                partner.last_pos_order_date = max(
                    purchase_orders.mapped('date_order'))
                # Reset cờ cảnh báo rớt hạng khi khách có đơn hàng mới (Tab 2 Phase 2)
                if partner.last_downgrade_warning_date:
                    partner.last_downgrade_warning_date = False
                # Issue L15: Tự động hạ cờ VIP Silent Care khi khách đã ghé ăn lại thành công
                if partner.fnb_vip_silent_care:
                    latest_order = purchase_orders.sorted('date_order', reverse=True)[0]
                    order_date = fields.Date.to_date(latest_order.date_order)
                    if not partner.fnb_vip_silent_care_date or order_date >= partner.fnb_vip_silent_care_date:
                        partner.fnb_vip_silent_care = False
                # Nếu có đơn POS hợp lệ và không phải User nội bộ -> Tự động flag khách hàng F&B
                if not (partner.user_ids and any(not u.share for u in partner.user_ids)):
                    partner.is_fnb_customer = True
                    if not partner.fnb_customer_code:
                        partner.fnb_customer_code = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.customer') or 'KH-00001'
            else:
                partner.last_pos_order_date = False

    def action_clear_vip_silent_care(self):
        """Cho phép Quản lý/CSKH chủ động tắt cờ sau khi đã phục vụ chu đáo khách VIP tại bàn."""
        for rec in self:
            rec.write({'fnb_vip_silent_care': False})
            rec.message_post(
                body=Markup(_("⭐ <b>HOÀN TẤT CHĂM SÓC NGẦM:</b> Quản lý/Nhân sự đã hoàn tất tiếp đón chu đáo khách VIP tại quán.")),
                subtype_xmlid='mail.mt_note'
            )
        return True

    @api.depends('pos_order_ids.state', 'pos_order_ids.amount_total', 'pos_order_ids.date_order')
    def _compute_fnb_join_date(self):
        """Xác định Ngày tham gia đầu tiên của khách hàng:
        - Ưu tiên: Ngày của hóa đơn POS mua hàng hoàn tất sớm nhất (amount_total > 0).
        - Giữ nguyên giá trị fnb_join_date nếu đã được thiết lập trước đó (phục vụ di chuyển dữ liệu cũ).
        - Fallback: Ngày tạo hồ sơ khách hàng create_date hoặc hôm nay.
        """
        import datetime
        for partner in self:
            valid_orders = partner.pos_order_ids.filtered(
                lambda o: o.state in ['paid', 'done', 'invoiced'] and o.amount_total > 0 and o.date_order)
            if valid_orders:
                earliest_order_date = min(valid_orders.mapped('date_order'))
                partner.fnb_join_date = earliest_order_date.date() if isinstance(earliest_order_date, datetime.datetime) else earliest_order_date
            elif partner.fnb_join_date:
                continue
            elif partner.create_date:
                partner.fnb_join_date = partner.create_date.date()
            else:
                partner.fnb_join_date = fields.Date.today()

    def _inverse_fnb_join_date(self):
        """Cho phép thiết lập ngày gia nhập khi khởi tạo hoặc di chuyển dữ liệu cũ."""
        pass

    # 6. Đếm Ticket
    fnb_ticket_count = fields.Integer(string='Số Ticket', compute='_compute_fnb_ticket_count',
                                      help='Tổng số lượng khiếu nại (Ticket) liên quan đến khách hàng này.')

    def _compute_fnb_ticket_count(self):
        for partner in self:
            partner.fnb_ticket_count = self.env['crm.fnb.ticket'].sudo().search_count(
                [('partner_id', '=', partner.id)])

    def action_view_fnb_tickets(self):
        self.ensure_one()
        return {
            'name': 'Customer Tickets',
            'type': 'ir.actions.act_window',
            'res_model': 'crm.fnb.ticket',
            'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id},
        }

    def action_view_pos_order(self):
        """Đồng bộ domain xem đơn hàng POS với toàn bộ cây liên hệ.
        Tránh lỗi Odoo gốc: Smart button đếm theo child_of nhưng click mở ra chỉ lọc partner_id = self.id.
        """
        self.ensure_one()
        action = super().action_view_pos_order()
        all_partners = self.with_context(active_test=False).search([('id', 'child_of', self.ids)])
        action['domain'] = [('partner_id', 'in', all_partners.ids)]
        return action

    def _compute_target_fnb_tier(self, tiers=None, rules=None, now=None):
        """Tính toán Hạng F&B mục tiêu cho khách hàng dựa trên:
        1. Tổng chi tiêu POS (pos_total_spent) & Số đơn hoàn thành (pos_order_count)
        2. Chế tài Giáng hạng (crm.fnb.downgrade.rule) dựa trên ngày giao dịch cuối (last_pos_order_date):
           - Inactive > inactive_months của reset_to_new (mặc định 12 tháng): Reset về Hạng sàn thấp nhất (New).
           - Inactive > inactive_months của down_1_level (mặc định 3 tháng): Tụt 1 bậc so với hạng chi tiêu đạt được.
           - Inactive trong hạn (<= 3 tháng): Đạt hạng tối đa theo chi tiêu tích lũy.
        Nguyên tắc cốt lõi: Đảm bảo tính nhất quán (Idempotency) giữa Upgrade và Downgrade,
        triệt tiêu 100% hiện tượng hạ hạng xong bị nâng ngược lại (Tier Flapping).
        """
        self.ensure_one()
        if tiers is None:
            tiers = self.env['crm.fnb.customer.tier'].sudo().search([], order='sequence asc, id asc')
        if not tiers:
            return False, 'normal', 0

        lowest_tier = tiers[-1]

        # 1. Tìm Hạng đạt được theo tổng chi tiêu và số đơn (Base Earned Tier)
        order_count = self.pos_order_count or 0
        total_spent = self.pos_total_spent or 0.0
        base_tier = False

        for tier in tiers:
            match = False
            if tier.condition_logic == 'and':
                if order_count >= tier.min_order_count and total_spent >= tier.min_amount:
                    match = True
            else:  # logic 'or'
                if order_count >= tier.min_order_count or total_spent >= tier.min_amount:
                    match = True
            if match:
                base_tier = tier
                break

        if not base_tier:
            base_tier = lowest_tier

        # 2. Áp dụng chế tài hạ hạng theo thời gian ngưng giao dịch
        if rules is None:
            rule_reset = self.env['crm.fnb.downgrade.rule'].sudo().search([('action_type', '=', 'reset_to_new'), ('active', '=', True)], limit=1)
            rule_down_1 = self.env['crm.fnb.downgrade.rule'].sudo().search([('action_type', '=', 'down_1_level'), ('active', '=', True)], limit=1)
        else:
            rule_reset, rule_down_1 = rules

        from dateutil.relativedelta import relativedelta
        if now is None:
            now = fields.Datetime.now()

        last_active = self.last_pos_order_date or self.create_date

        if last_active:
            # Tầng 1: Reset về New nếu vắng mặt vượt mốc reset_to_new (mặc định 12 tháng)
            if rule_reset and rule_reset.inactive_months > 0:
                cutoff_reset = now - relativedelta(months=rule_reset.inactive_months)
                if last_active < cutoff_reset:
                    return lowest_tier, 'reset_to_new', rule_reset.inactive_months

            # Tầng 2: Tụt 1 bậc nếu vắng mặt vượt mốc down_1_level (mặc định 3 tháng)
            if rule_down_1 and rule_down_1.inactive_months > 0:
                cutoff_down = now - relativedelta(months=rule_down_1.inactive_months)
                if last_active < cutoff_down:
                    # Tìm hạng thấp hơn 1 cấp so với base_tier (sequence lớn hơn)
                    lower_tiers = tiers.filtered(lambda t: t.sequence > base_tier.sequence)
                    target = lower_tiers[0] if lower_tiers else lowest_tier
                    return target, 'down_1_level', rule_down_1.inactive_months

        return base_tier, 'normal', 0

    def action_sync_fnb_tier(self):
        """Đồng bộ / Nâng hạng cho danh sách khách hàng.
        Được gọi bởi:
        - Nút bấm thủ công trên giao diện Partner (Server Action)
        - Cronjob tự động chạy 2h sáng (_cron_upgrade_customer_tiers)
        - Tự động tái phân hạng khi Cấu hình Hạng thay đổi
        """
        tiers = self.env['crm.fnb.customer.tier'].sudo().search(
            [], order='sequence asc, id asc')
        if not tiers:
            return

        rule_reset = self.env['crm.fnb.downgrade.rule'].sudo().search([('action_type', '=', 'reset_to_new'), ('active', '=', True)], limit=1)
        rule_down_1 = self.env['crm.fnb.downgrade.rule'].sudo().search([('action_type', '=', 'down_1_level'), ('active', '=', True)], limit=1)
        rules = (rule_reset, rule_down_1)
        now = fields.Datetime.now()

        updated_count = 0
        for partner in self.sudo():
            # 1. User Nội bộ: Tuyệt đối không bao giờ là Khách hàng F&B
            if partner.user_ids and any(not u.share for u in partner.user_ids):
                if partner.fnb_customer_segment or partner.is_fnb_customer or partner.fnb_customer_code:
                    super(ResPartner, partner).write({
                        'fnb_customer_segment': False,
                        'is_fnb_customer': False,
                        'fnb_customer_code': False,
                    })
                continue

            # 2. Lá chắn thép Công ty: Có thể là Khách hàng F&B nhưng KHÔNG BAO GIỜ gán Hạng Loyalty cá nhân (B2C)
            if partner.is_company:
                if partner.fnb_customer_segment:
                    super(ResPartner, partner).write({
                        'fnb_customer_segment': False
                    })
                if partner.is_fnb_customer and not partner.fnb_customer_code:
                    code = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.customer') or 'KH-00001'
                    super(ResPartner, partner).write({'fnb_customer_code': code})
                continue

            target_tier, reason_type, inactive_months = partner._compute_target_fnb_tier(tiers=tiers, rules=rules, now=now)
            order_count = partner.pos_order_count or 0
            total_spent = partner.pos_total_spent or 0.0

            # Cập nhật và ghi log nếu có thay đổi hoặc chưa có hạng
            if target_tier and partner.fnb_customer_segment != target_tier:
                old_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else 'Chưa có hạng'
                vals_update = {
                    'fnb_customer_segment': target_tier.id,
                    'is_fnb_customer': True,
                }
                if not partner.fnb_customer_code:
                    vals_update['fnb_customer_code'] = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.customer') or 'KH-00001'
                super(ResPartner, partner).write(vals_update)
                updated_count += 1
                if reason_type == 'reset_to_new':
                    partner.message_post(
                        body=f"Hạ hạng tự động (Cron 2h AM): Khách hàng không có giao dịch trong {inactive_months} tháng. Reset từ {old_name} về {target_tier.name}.")
                elif reason_type == 'down_1_level':
                    partner.message_post(
                        body=f"Hạ hạng tự động (Cron 2h AM): Khách hàng không có giao dịch trong {inactive_months} tháng. Giáng từ {old_name} về {target_tier.name}.")
                else:
                    partner.message_post(
                        body=f"Hệ thống đã cập nhật hạng khách hàng: {old_name} -> {target_tier.name} (Đơn POS: {order_count}, Chi tiêu: {total_spent:,.0f} VNĐ)")
                # Xử lý L08: Tự động hoàn tất Activity "Khách hàng sắp thăng hạng" khi thăng hạng
                if reason_type not in ('reset_to_new', 'down_1_level'):
                    act_to_close = self.env['mail.activity'].sudo().search([
                        ('res_model', '=', 'res.partner'),
                        ('res_id', '=', partner.id),
                        ('summary', '=', 'Khách hàng sắp thăng hạng'),
                    ])
                    if act_to_close:
                        act_to_close.action_feedback(
                            feedback=f"Hoàn tất tự động: Khách hàng đã đạt hạng {target_tier.name}."
                        )
            elif (partner.fnb_customer_segment or order_count > 0) and not partner.is_fnb_customer:
                # Tự động flag Khách hàng F&B nếu có hạng hoặc có đơn POS
                vals_update = {'is_fnb_customer': True}
                if not partner.fnb_customer_code:
                    vals_update['fnb_customer_code'] = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.customer') or 'KH-00001'
                super(ResPartner, partner).write(vals_update)
            elif partner.is_fnb_customer and not partner.fnb_customer_code:
                code = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.customer') or 'KH-00001'
                super(ResPartner, partner).write({'fnb_customer_code': code})

        # Kiểm tra cảnh báo cận biên thăng hạng cho các khách hàng vừa đồng bộ
        self.sudo()._check_upcoming_tier_alert()

        _logger.info(
            "[F&B CRM Sync Tier] Quét %s khách hàng: %s khách được cập nhật hạng mới.",
            len(self), updated_count
        )

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Đồng Bộ Hạng Khách Hàng'),
                'message': _('Đã quét %s khách hàng: %s khách được cập nhật hạng mới.') % (len(self), updated_count),
                'type': 'success' if updated_count > 0 else 'info',
                'sticky': False,
            }
        }

    def _evaluate_fnb_tier(self):
        """Phân hạng khách hàng (Tương thích ngược gọi action_sync_fnb_tier)."""
        self.action_sync_fnb_tier()

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('is_company'):
                vals['fnb_customer_segment'] = False
                # Nếu không tạo từ menu F&B CRM hoặc không truyền is_fnb_customer -> mặc định False
                if not (vals.get('is_fnb_customer') or self.env.context.get('default_is_fnb_customer')):
                    vals['is_fnb_customer'] = False

        records = super(ResPartner, self).create(vals_list)

        for rec in records:
            # User nội bộ: Tuyệt đối không bao giờ là Khách hàng F&B
            if rec.user_ids and any(not u.share for u in rec.user_ids):
                if rec.fnb_customer_segment or rec.is_fnb_customer or rec.fnb_customer_code:
                    super(ResPartner, rec).write({
                        'fnb_customer_segment': False,
                        'is_fnb_customer': False,
                        'fnb_customer_code': False,
                    })
            else:
                if rec.is_company and rec.fnb_customer_segment:
                    super(ResPartner, rec).write({
                        'fnb_customer_segment': False
                    })
                if rec.is_fnb_customer and not rec.fnb_customer_code:
                    code = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.customer') or 'KH-00001'
                    super(ResPartner, rec).write({'fnb_customer_code': code})
        return records

    def write(self, vals):
        # Lưu trạng thái cũ để so sánh
        old_tiers = {rec.id: rec.fnb_customer_segment for rec in self}

        res = super(ResPartner, self).write(vals)

        # LÁ CHẮN THÉP: Quét lại sau khi Mass Sync, tước cờ F&B của Internal User và tước Hạng B2C của Company
        if 'fnb_customer_segment' in vals or 'is_fnb_customer' in vals or 'user_ids' in vals:
            for rec in self:
                if rec.user_ids and any(not u.share for u in rec.user_ids):
                    if rec.fnb_customer_segment or rec.is_fnb_customer or rec.fnb_customer_code:
                        super(ResPartner, rec).write({
                            'fnb_customer_segment': False,
                            'is_fnb_customer': False,
                            'fnb_customer_code': False,
                        })
                else:
                    if rec.is_company and rec.fnb_customer_segment:
                        super(ResPartner, rec).write({
                            'fnb_customer_segment': False
                        })
                    if rec.is_fnb_customer and not rec.fnb_customer_code:
                        code = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.customer') or 'KH-00001'
                        super(ResPartner, rec).write({'fnb_customer_code': code})

        for rec in self:
            # 1. Ghi log nếu hạng thay đổi
            if 'fnb_customer_segment' in vals:
                old_tier = old_tiers.get(rec.id)
                old_name = old_tier.name if old_tier else 'Mặc định'
                new_name = rec.fnb_customer_segment.name if rec.fnb_customer_segment else 'Mặc định'
                if old_name != new_name:
                    rec.message_post(
                        body=f"Trạng thái Hạng khách hàng thay đổi: {old_name} -> {new_name}")
                rec._check_upcoming_tier_alert()

        return res

    def _check_upcoming_tier_alert(self):
        """Kiểm tra và tạo Activity To-Do + Ghi log Chatter khi khách hàng sắp đạt mốc thăng hạng tiếp theo.
        Hoàn toàn nội bộ trong app, không gửi mail SMTP ra ngoài.
        """
        cskh_users = self.env['crm.fnb.ticket'].sudo()._get_cskh_team_users()
        if not cskh_users:
            admin_user = self.env.ref('base.user_admin', raise_if_not_found=False)
            cskh_users = admin_user if admin_user else self.env.user

        for partner in self:
            # Bỏ qua nếu là công ty hoặc user nội bộ
            if partner.is_company or (partner.user_ids and any(not u.share for u in partner.user_ids)):
                continue

            current_tier = partner.fnb_customer_segment
            if not current_tier:
                lowest_tier = self.env['crm.fnb.customer.tier'].search([], order='sequence desc', limit=1)
                current_seq = (lowest_tier.sequence + 1) if lowest_tier else 999
            else:
                current_seq = current_tier.sequence

            # ĐẢO CHIỀU SEQUENCE: Tìm hạng cao hơn liền kề (sequence NHỎ HƠN current_seq, lấy sequence lớn nhất trong đó)
            next_tier = self.env['crm.fnb.customer.tier'].search([
                ('sequence', '<', current_seq)
            ], order='sequence desc', limit=1)

            if not next_tier:
                continue  # Đã đạt hạng cao nhất (ví dụ VIP), không còn hạng nào cao hơn

            pos_spent = partner.pos_total_spent or 0.0
            pos_count = partner.pos_order_count or 0
            margin_amount = next_tier.min_amount - pos_spent
            margin_order = next_tier.min_order_count - pos_count

            is_near_amount = (margin_amount > 0 and margin_amount <= next_tier.alert_amount_margin) if next_tier.alert_amount_margin > 0 else False
            is_near_order = (margin_order > 0 and margin_order <= next_tier.alert_order_margin) if next_tier.alert_order_margin > 0 else False

            if is_near_amount or is_near_order:
                existing_activity = self.env['mail.activity'].search_count([
                    ('res_model', '=', 'res.partner'),
                    ('res_id', '=', partner.id),
                    ('summary', '=', 'Khách hàng sắp thăng hạng')
                ])
                if existing_activity == 0:
                    act_counts = self.env['mail.activity'].sudo()._read_group([
                        ('user_id', 'in', cskh_users.ids),
                        ('res_model', '=', 'res.partner')
                    ], ['user_id'], ['__count'])
                    count_dict = {u.id: 0 for u in cskh_users}
                    for user_rec, count in act_counts:
                        uid = user_rec.id if user_rec else False
                        if uid in count_dict:
                            count_dict[uid] = count
                    min_count = min(count_dict.values())
                    candidates = [uid for uid, c in count_dict.items() if c == min_count]
                    min_user_id = candidates[0] if candidates else cskh_users[0].id

                    detail_reasons = []
                    if is_near_amount:
                        detail_reasons.append(f"{margin_amount:,.0f} VNĐ")
                    if is_near_order:
                        detail_reasons.append(f"{margin_order} đơn POS")
                    reason_str = " hoặc ".join(detail_reasons)

                    todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
                    if not todo_type:
                        todo_type = self.env['mail.activity.type'].search([], limit=1)

                    # 1. Tạo Activity To-Do nội bộ trong hồ sơ khách hàng
                    self.env['mail.activity'].sudo().create({
                        'res_model_id': self.env['ir.model']._get_id('res.partner'),
                        'res_id': partner.id,
                        'user_id': min_user_id,
                        'activity_type_id': todo_type.id if todo_type else False,
                        'summary': 'Khách hàng sắp thăng hạng',
                        'note': f'Khách hàng cần mua thêm {reason_str} để thăng hạng lên {next_tier.name}. Hãy liên hệ chăm sóc hoặc tặng ưu đãi!',
                        'date_deadline': fields.Date.today(),
                    })

                    # 2. Ghi thêm ghi chú nội bộ vào Chatter
                    partner.message_post(
                        body=Markup(
                            f"Cảnh báo hệ thống: Khách hàng sắp đạt mốc thăng hạng <b>{html.escape(next_tier.name)}</b> (còn thiếu {html.escape(reason_str)}). Đã tạo lịch công việc CSKH."
                        ),
                        subtype_xmlid='mail.mt_note'
                    )

    def _check_and_promote_tier_if_eligible(self):
        """Thăng hạng nhanh cho khách hàng nếu đủ điều kiện (Dùng cho Micro-batch 15m và JIT tại Điểm chạm).
        - Chỉ thực hiện THĂNG HẠNG (sequence nhỏ hơn hạng hiện tại). Tuyệt đối không giáng hạng.
        - Tự động hoàn tất (action_feedback) các mail.activity 'Khách hàng sắp thăng hạng' (L08).
        - Ghi log Chatter xác nhận.
        """
        tiers = self.env['crm.fnb.customer.tier'].sudo().search([], order='sequence asc, id asc')
        if not tiers:
            return False

        upgraded = False
        for partner in self.sudo():
            if partner.is_company:
                continue
            if partner.user_ids and any(not u.share for u in partner.user_ids):
                continue

            order_count = partner.pos_order_count or 0
            total_spent = partner.pos_total_spent or 0.0
            target_tier = False

            for tier in tiers:
                match = False
                if tier.condition_logic == 'and':
                    if order_count >= tier.min_order_count and total_spent >= tier.min_amount:
                        match = True
                else:  # logic 'or'
                    if order_count >= tier.min_order_count or total_spent >= tier.min_amount:
                        match = True
                if match:
                    target_tier = tier
                    break

            if not target_tier:
                continue

            current_tier = partner.fnb_customer_segment
            is_upgrade = False
            if not current_tier:
                is_upgrade = True
            elif target_tier.sequence < current_tier.sequence:
                is_upgrade = True

            if is_upgrade:
                old_name = current_tier.name if current_tier else _('Chưa có hạng')
                vals_update = {
                    'fnb_customer_segment': target_tier.id,
                    'is_fnb_customer': True,
                }
                if not partner.fnb_customer_code:
                    vals_update['fnb_customer_code'] = self.env['ir.sequence'].sudo().next_by_code('crm.fnb.customer') or 'KH-00001'

                super(ResPartner, partner).write(vals_update)
                upgraded = True

                partner.message_post(
                    body=f"Hệ thống đã thăng hạng khách hàng: {old_name} -> {target_tier.name} (Đơn POS: {order_count}, Chi tiêu: {total_spent:,.0f} VNĐ)",
                    subtype_xmlid='mail.mt_note'
                )

                # Xử lý L08: Tự động hoàn tất Activity "Khách hàng sắp thăng hạng"
                act_to_close = self.env['mail.activity'].sudo().search([
                    ('res_model', '=', 'res.partner'),
                    ('res_id', '=', partner.id),
                    ('summary', '=', 'Khách hàng sắp thăng hạng'),
                ])
                if act_to_close:
                    act_to_close.action_feedback(
                        feedback=f"Hoàn tất tự động: Khách hàng đã đạt hạng {target_tier.name}."
                    )

                # Kiểm tra cảnh báo mốc tiếp theo
                partner._check_upcoming_tier_alert()

        return upgraded

    @api.model
    def _cron_micro_batch_upgrade_tiers(self):
        """Cronjob 15 phút: Quét và thăng hạng nhanh cho khách hàng có phát sinh đơn POS gần đây."""
        from dateutil.relativedelta import relativedelta
        cutoff_time = fields.Datetime.now() - relativedelta(minutes=45)
        partners = self.search([
            ('is_company', '=', False),
            ('is_fnb_customer', '=', True),
            ('last_pos_order_date', '>=', cutoff_time),
            '|', ('user_ids', '=', False), ('user_ids.share', '=', True)
        ])
        _logger.info("[F&B CRM Micro-Batch 15m] Bắt đầu quét %s khách hàng có đơn POS gần đây...", len(partners))
        upgraded_count = 0
        for partner in partners:
            old_tier = partner.fnb_customer_segment
            partner._check_and_promote_tier_if_eligible()
            if partner.fnb_customer_segment != old_tier:
                upgraded_count += 1
        _logger.info("[F&B CRM Micro-Batch 15m] Hoàn tất quét %s khách: %s khách được thăng hạng mới.", len(partners), upgraded_count)

    @api.model
    def _cron_upgrade_customer_tiers(self):
        """Cronjob 2h sáng (19:00 UTC): Quét và tự động thăng hạng khách hàng đạt điều kiện"""
        _logger.info("[F&B CRM Cron Upgrade] Bắt đầu quét khách hàng để kiểm tra thăng hạng...")
        partners = self.search([
            ('is_company', '=', False),
            ('pos_order_count', '>', 0),
            '|', ('user_ids', '=', False), ('user_ids.share', '=', True)
        ])
        if partners:
            partners.action_sync_fnb_tier()
        else:
            _logger.info("[F&B CRM Cron Upgrade] Không có khách hàng nào có đơn POS để quét.")

    @api.model
    def _cron_downgrade_customer_tiers(self):
        """Cronjob 2h sáng (19:00 UTC): Tự động hạ hạng khách hàng lâu không mua hàng.
        Hỗ trợ 2 Option cấu hình động từ crm.fnb.downgrade.rule:
        - Option 1 (Reset về New): action_type == 'reset_to_new' (mặc định 12 tháng)
        - Option 2 (Tụt 1 hạng): action_type == 'down_1_level' (mặc định 3 tháng)
        """
        _logger.info("[F&B CRM Cron Downgrade] Bắt đầu quét khách hàng để kiểm tra hạ hạng...")
        rule_reset = self.env['crm.fnb.downgrade.rule'].sudo().search([('action_type', '=', 'reset_to_new'), ('active', '=', True)], limit=1)
        rule_down_1 = self.env['crm.fnb.downgrade.rule'].sudo().search([('action_type', '=', 'down_1_level'), ('active', '=', True)], limit=1)

        if not rule_reset and not rule_down_1:
            _logger.info("[F&B CRM Cron Downgrade] Không có luật hạ hạng nào đang kích hoạt.")
            return

        partners = self.search([
            ('fnb_customer_segment', '!=', False),
            ('is_company', '=', False),
            '|', ('user_ids', '=', False), ('user_ids.share', '=', True)
        ])
        if not partners:
            _logger.info("[F&B CRM Cron Downgrade] Không có khách hàng cá nhân nào đang mang hạng F&B.")
            return

        tiers = self.env['crm.fnb.customer.tier'].sudo().search([], order='sequence asc, id asc')
        rules = (rule_reset, rule_down_1)
        now = fields.Datetime.now()
        downgraded_count = 0

        for partner in partners:
            target_tier, reason_type, inactive_months = partner._compute_target_fnb_tier(tiers=tiers, rules=rules, now=now)
            current_tier = partner.fnb_customer_segment
            # Chỉ hạ hạng khi target_tier có sequence lớn hơn current_tier (tức là bậc thấp hơn)
            if target_tier and current_tier and target_tier.sequence > current_tier.sequence:
                old_name = current_tier.name
                super(ResPartner, partner).write({'fnb_customer_segment': target_tier.id})
                downgraded_count += 1
                if reason_type == 'reset_to_new':
                    partner.message_post(
                        body=f"Hạ hạng tự động (Cron 2h AM): Khách hàng không có giao dịch trong {inactive_months} tháng. Reset từ {old_name} về {target_tier.name}.")
                elif reason_type == 'down_1_level':
                    partner.message_post(
                        body=f"Hạ hạng tự động (Cron 2h AM): Khách hàng không có giao dịch trong {inactive_months} tháng. Giáng từ {old_name} về {target_tier.name}.")

        _logger.info(
            "[F&B CRM Cron Downgrade] Quét %s khách hàng có hạng: %s khách bị giáng hạng.",
            len(partners), downgraded_count
        )

    # =========================================================================
    # TAB 2 (PHASE 2): ĐIỂM 2.2 - XỬ LÝ SINH NHẬT & ĐIỂM 2.3 - CẢNH BÁO RỚT HẠNG
    # =========================================================================

    def _get_effective_birthday_date(self, year=None):
        """Trả về ngày sinh nhật của khách hàng trong một năm nhất định (mặc định năm hiện tại).
        Xử lý corner case ngày 29/02:
        - Vào năm nhuận: Ngày sinh nhật là 29/02.
        - Vào năm không nhuận: Tự động ánh xạ về ngày 28/02 (ngày cuối tháng 2) để không bị crash và không bỏ sót khách.
        """
        self.ensure_one()
        if not self.fnb_birthday:
            return False
        import calendar
        import datetime
        target_year = year or fields.Date.today().year
        b_month = self.fnb_birthday.month
        b_day = self.fnb_birthday.day
        if b_month == 2 and b_day == 29 and not calendar.isleap(target_year):
            b_day = 28
        return datetime.date(target_year, b_month, b_day)

    @api.model
    def _cron_process_birthday_care(self):
        """Cron hàng đêm: Quét sinh nhật khách hàng và gửi thư chúc mừng theo cấu hình.
        - Đọc birthday_lead_days (số ngày báo trước, default=3).
        - Đọc birthday_auto_email (công tắc gửi mail, default=False).
        - Lọc nhóm khách theo Cơ chế 2 Tầng Hybrid: customer_tier.get_effective_care_tiers().
        - Target date = today + timedelta(days=lead_days).
        - Kiểm tra chống gửi trùng lặp: last_birthday_care_year != target_date.year.
        """
        import datetime
        from datetime import timedelta
        ICP = self.env['ir.config_parameter'].sudo()
        bday_auto = ICP.get_param('crm_fnb.birthday_auto_email', 'False') in ('True', '1', True)
        lead_days = int(ICP.get_param('crm_fnb.birthday_lead_days', '3'))
        tmpl_id = ICP.get_param('crm_fnb.birthday_template_id', False)
        template = self.env['crm.fnb.survey.template'].sudo().browse(int(tmpl_id)) if tmpl_id and str(tmpl_id).isdigit() else False
        if not template or not template.exists():
            template = self.env['crm.fnb.survey.template'].sudo().search([
                ('template_type', '=', 'birthday'),
                ('active', '=', True)
            ], limit=1)

        effective_tiers = self.env['crm.fnb.customer.tier'].get_effective_care_tiers()
        today = fields.Date.today()
        target_date = today + timedelta(days=lead_days)
        target_year = target_date.year

        # Tìm các khách hàng có fnb_birthday và thuộc effective_tiers
        domain = [
            ('fnb_birthday', '!=', False),
            ('active', '=', True),
            ('is_internal_user', '=', False),
            '|',
            ('last_birthday_care_year', '=', False),
            ('last_birthday_care_year', '!=', target_year),
        ]
        if effective_tiers:
            domain.append(('fnb_customer_segment', 'in', effective_tiers.ids))

        partners = self.search(domain)
        celebrated_partners = self.env['res.partner']

        for p in partners:
            eff_bday = p._get_effective_birthday_date(target_year)
            if eff_bday == target_date:
                celebrated_partners |= p

        _logger.info("[F&B Birthday Care] Quét ngày mục tiêu %s (Lead %s ngày): Tìm thấy %s khách hàng sinh nhật.", target_date, lead_days, len(celebrated_partners))

        # Lấy danh sách nhân sự CSKH để phân bổ luân phiên (Round-Robin) nhắc việc sinh nhật
        cskh_group = self.env.ref('crm_fnb_customer_care.group_fnb_cskh', raise_if_not_found=False)
        cskh_users = cskh_group.all_user_ids.filtered(lambda u: u.active) if cskh_group else self.env['res.users']
        if not cskh_users:
            om_group = self.env.ref('crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
            cskh_users = om_group.all_user_ids.filtered(lambda u: u.active) if om_group else self.env.user

        todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        if not todo_type:
            todo_type = self.env['mail.activity.type'].sudo().search([], limit=1)

        bday_idx = 0
        for partner in celebrated_partners:
            partner.last_birthday_care_year = target_year
            assignee = cskh_users[bday_idx % len(cskh_users)] if cskh_users else self.env.user
            bday_idx += 1

            # Tạo Activity To-Do nhắc việc sinh nhật cho CSKH theo Round-Robin
            tier_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else _('Thành viên')
            act_summary = f"[SINH NHẬT] Chuẩn bị chúc mừng sinh nhật khách hàng {partner.name} ({tier_name})"
            act_note = Markup(_(
                "<p>Khách hàng <b>%s</b> (Hạng: <b>%s</b>) có sinh nhật vào ngày <b>%s</b> (sau %s ngày nữa).<br/>"
                "➔ <i>Vui lòng chuẩn bị lời chúc, quà tặng hoặc ưu đãi sinh nhật khi khách ghé nhà hàng.</i></p>"
            )) % (partner.name, tier_name, partner.fnb_birthday.strftime('%d/%m/%Y'), lead_days)

            self.env['mail.activity'].sudo().create({
                'res_id': partner.id,
                'res_model_id': self.env['ir.model']._get_id('res.partner'),
                'activity_type_id': todo_type.id if todo_type else False,
                'summary': act_summary,
                'note': act_note,
                'user_id': assignee.id,
                'date_deadline': target_date,
            })

            if bday_auto and partner.email:
                subject = template.render_birthday_subject(partner) if template else f"Chúc mừng sinh nhật {partner.name}!"
                body_html = template.render_birthday_body(partner) if template else f"<p>Kính gửi <b>{partner.name}</b>, Chúc bạn sinh nhật vui vẻ!</p>"
                self.env['mail.mail'].sudo().create({
                    'subject': subject,
                    'email_to': partner.email,
                    'body_html': body_html,
                    'model': 'res.partner',
                    'res_id': partner.id,
                }).send()
                partner.message_post(
                    body=Markup(_("<b>ĐÃ GỬI EMAIL CHÚC MỪNG SINH NHẬT:</b><br/>"
                                   "  • <b>Tiêu đề:</b> %s<br/>"
                                   "  • <b>Người nhận:</b> %s (%s)<br/>"
                                   "  • <b>Sinh nhật thực tế:</b> %s (Báo trước: %s ngày)<br/>"
                                   "  • <b>Phân bổ nhắc việc CSKH:</b> <b>%s</b>")) % (
                        subject, partner.name, partner.email,
                        partner.fnb_birthday.strftime('%d/%m/%Y'), lead_days, assignee.name
                    ),
                    subtype_xmlid='mail.mt_note'
                )
            else:
                partner.message_post(
                    body=Markup(_("<b>ĐIỂM CHẠM SINH NHẬT KHÁCH HÀNG:</b><br/>"
                                   "Khách hàng có sinh nhật vào ngày %s (sau %s ngày nữa).<br/>"
                                   "• Chế độ tự động gửi email đang TẮT.<br/>"
                                   "• Đã phân bổ việc chuẩn bị chăm sóc sinh nhật cho CSKH: <b>%s</b>.")) % (
                        partner.fnb_birthday.strftime('%d/%m/%Y'), lead_days, assignee.name
                    ),
                    subtype_xmlid='mail.mt_note'
                )
        return len(celebrated_partners)

    @api.model
    def _cron_check_downgrade_warnings(self):
        """Cron hàng đêm: Quét các khách hàng sắp bị tụt hạng trước 30 ngày (hoặc warning_days_before trên luật hạ hạng).
        - Đọc cấu hình downgrade_warning_enabled (default True).
        - Đọc cấu hình downgrade_warning_days (default 30 ngày).
        - Chống gửi lặp: Chỉ gửi 1 lần duy nhất trong chu kỳ (last_downgrade_warning_date rỗng hoặc đã gửi cách đây > 30 ngày).
        - Gửi mail cảnh báo và ghi log Chatter.
        """
        import datetime
        from datetime import timedelta
        ICP = self.env['ir.config_parameter'].sudo()
        enabled = ICP.get_param('crm_fnb.downgrade_warning_enabled', 'True') in ('True', '1', True)
        if not enabled:
            _logger.info("[F&B Downgrade Warning] Tính năng cảnh báo rớt hạng đang TẮT.")
            return 0

        global_warning_days = int(ICP.get_param('crm_fnb.downgrade_warning_days', '30'))

        # Tìm các luật hạ hạng đang active
        rules = self.env['crm.fnb.downgrade.rule'].sudo().search([('active', '=', True)])
        if not rules:
            return 0

        # Lấy tất cả khách hàng đang có hạng thành viên
        partners = self.search([
            ('fnb_customer_segment', '!=', False),
            ('active', '=', True),
            ('is_internal_user', '=', False),
        ])

        today = fields.Date.today()
        warned_count = 0

        # Lấy danh sách nhân sự CSKH để phân bổ luân phiên (Round-Robin)
        cskh_group = self.env.ref('crm_fnb_customer_care.group_fnb_cskh', raise_if_not_found=False)
        cskh_users = cskh_group.all_user_ids.filtered(lambda u: u.active) if cskh_group else self.env['res.users']
        if not cskh_users:
            om_group = self.env.ref('crm_fnb_customer_care.group_fnb_om', raise_if_not_found=False)
            cskh_users = om_group.all_user_ids.filtered(lambda u: u.active) if om_group else self.env.user

        for partner in partners:
            last_active = partner.last_pos_order_date or partner.create_date
            if not last_active:
                continue
            last_active_date = last_active.date() if isinstance(last_active, datetime.datetime) else last_active
            days_inactive = (today - last_active_date).days

            for rule in rules:
                rule_months = rule.inactive_months
                if rule_months <= 0:
                    continue
                rule_days = rule_months * 30
                warn_days_before = rule.warning_days_before or global_warning_days
                warning_threshold = rule_days - warn_days_before
                if warning_threshold <= 0:
                    continue

                if warning_threshold <= days_inactive < rule_days:
                    # Thỏa mãn ngưỡng cảnh báo!
                    if partner.last_downgrade_warning_date:
                        diff_days = (today - partner.last_downgrade_warning_date).days
                        if diff_days < warn_days_before:
                            continue

                    days_remaining = rule_days - days_inactive
                    partner.last_downgrade_warning_date = today
                    warned_count += 1

                    old_tier_name = partner.fnb_customer_segment.name or _('Thành viên')
                    target_tier = False
                    if rule.action_type == 'reset_to_new':
                        lowest = self.env['crm.fnb.customer.tier'].sudo().search([], order='sequence desc, id desc', limit=1)
                        target_tier = lowest.name if lowest else _('Khách Mới')
                    else:
                        next_tier = self.env['crm.fnb.customer.tier'].sudo().search([
                            ('sequence', '>', partner.fnb_customer_segment.sequence),
                            ('active', '=', True)
                        ], order='sequence asc', limit=1)
                        target_tier = next_tier.name if next_tier else _('Hạng tiêu chuẩn')

                    soft_deadline_date = today + timedelta(days=days_remaining)

                    # Đọc template cảnh báo rớt hạng (L16)
                    ICP = self.env['ir.config_parameter'].sudo()
                    dg_tpl_id = ICP.get_param('crm_fnb.downgrade_warning_template_id', False)
                    dg_tpl = self.env['crm.fnb.survey.template'].sudo().browse(int(dg_tpl_id)) if dg_tpl_id and str(dg_tpl_id).isdigit() else False
                    if not dg_tpl:
                        dg_tpl = self.env.ref('crm_fnb_customer_care.survey_tpl_downgrade_warning', raise_if_not_found=False)

                    extra_ctx = {
                        'so_ngay_khong_mua': days_inactive,
                        'days_inactive': days_inactive,
                        'so_ngay_con_lai': days_remaining,
                        'days_remaining': days_remaining,
                        'hang_hien_tai': old_tier_name,
                        'hang_thanh_vien': old_tier_name,
                        'hang_du_kien': target_tier,
                        'target_tier': target_tier,
                        'ngay_het_han': soft_deadline_date.strftime('%d/%m/%Y'),
                    }

                    if dg_tpl:
                        subject = dg_tpl.render_template_text(
                            dg_tpl.email_subject or f"Thông báo duy trì đặc quyền Hạng {old_tier_name} tại F&B",
                            partner=partner,
                            extra_context=extra_ctx
                        )
                        body_html = Markup(dg_tpl.render_template_text(
                            dg_tpl.intro_message or "",
                            partner=partner,
                            extra_context=extra_ctx
                        ))
                    else:
                        subject = f"Thông báo duy trì đặc quyền Hạng {old_tier_name} tại F&B"
                        body_html = Markup(_(
                            "<div style='font-family: Arial, sans-serif; line-height: 1.6;'>"
                            "<p>Kính gửi <b>%s</b>,</p>"
                            "<p>Hệ thống F&B ghi nhận bạn đã không phát sinh giao dịch trong <b>%s ngày</b> qua.</p>"
                            "<p style='color: #c0392b;'>⚠️ <b>Lưu ý quan trọng:</b> Bạn còn khoảng <b>%s ngày</b> nữa để duy trì đặc quyền Hạng <b>%s</b>. "
                            "Nếu không phát sinh đơn hàng mới, hạng thành viên dự kiến sẽ chuyển sang <b>%s</b>.</p>"
                            "<p>Hãy ghé ngay các chi nhánh nhà hàng gần nhất để thưởng thức các món ăn yêu thích và giữ nguyên quyền lợi hạng thẻ nhé!</p>"
                            "<p>Trân trọng,<br/><b>Ban Quản Lý F&B Customer Care</b></p>"
                            "</div>"
                        )) % (partner.name, days_inactive, days_remaining, old_tier_name, target_tier)

                    # Phân bổ nhân viên CSKH theo Round-Robin
                    assignee = cskh_users[warned_count % len(cskh_users)] if cskh_users else self.env.user
                    todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
                    if not todo_type:
                        todo_type = self.env['mail.activity.type'].sudo().search([], limit=1)

                    summary_text = f"[GỢI Ý CHĂM SÓC] Khách có nguy cơ rớt hạng [{old_tier_name} ➔ {target_tier}]"
                    note_html = Markup(
                        "<p><b>Khách hàng %s</b> đã <b>%s ngày</b> chưa phát sinh đơn hàng mới.<br/>"
                        "Còn khoảng <b>%s ngày</b> nữa (dự kiến: %s) khách sẽ bị chuyển sang hạng <b>%s</b>.<br/>"
                        "➔ <i>Vui lòng xem xét lịch sử dùng bữa của khách và toàn quyền quyết định có nên liên hệ chăm sóc / gửi ưu đãi giữ chân hay không.</i></p>"
                    ) % (
                        partner.name, days_inactive, days_remaining,
                        soft_deadline_date.strftime('%d/%m/%Y'), target_tier
                    )

                    self.env['mail.activity'].sudo().create({
                        'res_id': partner.id,
                        'res_model_id': self.env['ir.model']._get_id('res.partner'),
                        'activity_type_id': todo_type.id if todo_type else False,
                        'summary': summary_text,
                        'note': note_html,
                        'user_id': assignee.id,
                        'date_deadline': soft_deadline_date,
                    })

                    if partner.email:
                        self.env['mail.mail'].sudo().create({
                            'subject': subject,
                            'email_to': partner.email,
                            'body_html': body_html,
                            'model': 'res.partner',
                            'res_id': partner.id,
                        }).send()

                        chatter_note = Markup(_(
                            "<b>GỢI Ý GIỮ CHÂN TRƯỚC KHI RỚT HẠNG:</b><br/>"
                            "Khách hàng đã không mua hàng trong %s ngày. Dự kiến sẽ chuyển từ hạng <b>%s</b> sang <b>%s</b> sau %s ngày nữa.<br/>"
                            "• Đã gửi email giữ chân tới: %s.<br/>"
                            "• Đã phân bổ việc xem xét chăm sóc cho CSKH: <b>%s</b>."
                        )) % (days_inactive, old_tier_name, target_tier, days_remaining, partner.email, assignee.name)
                    else:
                        chatter_note = Markup(_(
                            "<b>GỢI Ý GIỮ CHÂN TRƯỚC KHI RỚT HẠNG:</b><br/>"
                            "Khách hàng đã không mua hàng trong %s ngày. Dự kiến sẽ chuyển từ hạng <b>%s</b> sang <b>%s</b> sau %s ngày nữa.<br/>"
                            "• Khách hàng chưa có email liên hệ — Đã phân bổ việc xem xét chăm sóc cho CSKH: <b>%s</b>."
                        )) % (days_inactive, old_tier_name, target_tier, days_remaining, assignee.name)

                    partner.message_post(body=chatter_note, subtype_xmlid='mail.mt_note')
                    break
        return warned_count

    @api.model
    def _cron_check_first_year_milestones(self):
        """Cron hàng đêm: Quét các khách hàng đạt mốc kỷ niệm trong năm đầu (Tab 1 Phase 2).
        - Đọc danh sách mốc từ model crm.fnb.milestone.rule (ưu tiên) hoặc ir.config_parameter.
        - Kiểm tra công tắc tự động gửi email 'crm_fnb.milestone_auto_email'.
        - Nếu bật auto email: Gửi thư tri ân theo mẫu riêng của mốc (nếu có) hoặc mẫu chung crm_fnb.milestone_template_id.
        - Luôn tạo To-Do Activity ngắn gọn, rõ ràng cho CSKH trên hồ sơ khách hàng.
        - Ghi log Chatter lưu vết và cập nhật last_milestone_care_day chống trùng lặp.
        - Áp dụng cửa sổ đối soát / quét bù 3 ngày (m <= days_active < m + 3) chống lọt khách.
        """
        import datetime

        # 1. Đọc mốc từ crm.fnb.milestone.rule (L18 Dynamic Rule Engine)
        milestone_rules = self.env['crm.fnb.milestone.rule'].sudo().search([('active', '=', True)], order='effective_days asc')
        rule_map = {}
        if milestone_rules:
            for r in milestone_rules:
                if 0 < r.effective_days <= 365:
                    rule_map[r.effective_days] = r
            milestones = sorted(rule_map.keys())
        else:
            ICP = self.env['ir.config_parameter'].sudo()
            milestone_str = ICP.get_param('crm_fnb.first_year_milestone_days', '30,90,180,365')
            milestones = sorted([int(x.strip()) for x in milestone_str.split(',') if x.strip().isdigit()])

        if not milestones:
            return 0

        ICP = self.env['ir.config_parameter'].sudo()
        auto_email = ICP.get_param('crm_fnb.milestone_auto_email', 'False') in ('True', '1', True)
        global_tpl_id = ICP.get_param('crm_fnb.milestone_template_id', False)
        global_template = self.env['crm.fnb.survey.template'].sudo().browse(int(global_tpl_id)) if global_tpl_id and str(global_tpl_id).isdigit() else False
        if not global_template:
            global_template = self.env.ref('crm_fnb_customer_care.survey_tpl_milestone', raise_if_not_found=False)

        today = fields.Date.today()
        # Lấy danh sách nhân viên CSKH để gán việc To-Do
        cskh_users = self.env['crm.fnb.ticket'].sudo()._get_cskh_team_users()
        if not cskh_users:
            admin_user = self.env.ref('base.user_admin', raise_if_not_found=False)
            cskh_users = admin_user if admin_user else self.env.user

        # Lấy tất cả khách hàng F&B đang hoạt động có ngày tham gia
        partners = self.search([
            ('fnb_join_date', '!=', False),
            ('active', '=', True),
            ('is_internal_user', '=', False),
        ])

        milestone_count = 0
        for partner in partners:
            days_active = (today - partner.fnb_join_date).days
            if days_active <= 0:
                continue

            # Tìm mốc thỏa mãn (chưa được chăm sóc mốc này)
            matched_m = False
            for m in milestones:
                if m <= days_active < (m + 3) and (partner.last_milestone_care_day or 0) < m:
                    matched_m = m
                    break

            if not matched_m:
                continue

            milestone_count += 1
            partner.last_milestone_care_day = matched_m

            matched_rule = rule_map.get(matched_m)
            rule_name = matched_rule.name if matched_rule else f"Mốc {matched_m} ngày"

            # Gán CSKH luân phiên
            assigned_user = cskh_users[milestone_count % len(cskh_users)]

            # 1. Tạo To-Do Activity với nội dung gãy gọn, súc tích (Microcopy chuẩn)
            todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
            if not todo_type:
                todo_type = self.env['mail.activity.type'].search([], limit=1)

            summary = f"[{rule_name}] Tri ân khách hàng"
            note_content = Markup(
                f"<p><b>{rule_name} đồng hành</b> (Gia nhập: {partner.fnb_join_date.strftime('%d/%m/%Y')})</p>"
                f"<p><b>Hành động:</b> Gọi/nhắn tri ân &rarr; Bấm [Đánh dấu xong].<br/>"
                f"⚠️ <i>Chỉ tạo Ticket khi khách đặt tiệc hoặc có khiếu nại.</i></p>"
            )

            existing_act = self.env['mail.activity'].search_count([
                ('res_model', '=', 'res.partner'),
                ('res_id', '=', partner.id),
                ('summary', '=', summary),
            ])
            if existing_act == 0:
                self.env['mail.activity'].sudo().create({
                    'res_model_id': self.env['ir.model']._get_id('res.partner'),
                    'res_id': partner.id,
                    'user_id': assigned_user.id,
                    'activity_type_id': todo_type.id if todo_type else False,
                    'summary': summary,
                    'note': note_content,
                    'date_deadline': today,
                })

            # 2. Tự động gửi Email nếu OM Bật công tắc
            email_sent = False
            if auto_email and partner.email:
                tpl = (matched_rule.template_id if matched_rule and matched_rule.template_id else global_template)
                extra_ctx = {
                    'so_ngay': matched_m,
                    'milestone_days': matched_m,
                    'ten_moc': rule_name,
                }
                if tpl:
                    subject = tpl.render_template_text(
                        tpl.email_subject or f"Tri ân {rule_name} đồng hành cùng F&B",
                        partner=partner,
                        extra_context=extra_ctx
                    )
                    body_html = tpl.render_template_text(
                        tpl.intro_message or "",
                        partner=partner,
                        extra_context=extra_ctx
                    )
                else:
                    subject = f"Tri ân {matched_m} ngày đồng hành cùng F&B"
                    body_html = (
                        f"<p>Kính gửi <b>{partner.name}</b>,</p>"
                        f"<p>Hôm nay đánh dấu cột mốc tròn <b>{matched_m} ngày</b> bạn đồng hành cùng F&B.</p>"
                        f"<p>Cảm ơn bạn đã luôn tin tưởng và ủng hộ chúng tôi!</p>"
                    )

                self.env['mail.mail'].sudo().create({
                    'subject': subject,
                    'email_to': partner.email,
                    'body_html': body_html,
                    'model': 'res.partner',
                    'res_id': partner.id,
                }).send()
                email_sent = True

            # 3. Ghi Note Chatter lưu vết
            chatter_msg = f"<b>KỶ NIỆM NĂM ĐẦU ({rule_name.upper()}):</b> " \
                          f"Khách hàng đạt mốc {matched_m} ngày đồng hành kể từ {partner.fnb_join_date.strftime('%d/%m/%Y')}."
            if email_sent:
                chatter_msg += f"<br/>Đã gửi email tri ân tự động tới {partner.email}."
            partner.message_post(body=Markup(chatter_msg), subtype_xmlid='mail.mt_note')

        return milestone_count
