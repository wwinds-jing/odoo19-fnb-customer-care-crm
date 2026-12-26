from odoo import api, models, fields, _  # type: ignore[import-not-found]
from odoo.exceptions import UserError  # type: ignore[import-not-found]


class CRMFNBCustomerTier(models.Model):
    _name = 'crm.fnb.customer.tier'
    _description = 'F&B Customer Tier'
    _order = 'sequence asc, id asc'

    name = fields.Char(string='Tên Hạng', required=True, translate=True,
                       help='Tên hạng khách hàng (Vd: VIP, Loyal, New).')
    sequence = fields.Integer(string='Thứ tự Ưu tiên', default=10, readonly=True,
                              help="Tự động sắp xếp từ Cao xuống Thấp dựa trên ngưỡng điều kiện (Số nhỏ hơn là hạng cao hơn: 10, 20, 30...).")
    min_amount = fields.Float(string='Tổng chi tiêu Tối thiểu', default=0.0,
                              help='Số tiền tối thiểu khách phải chi tiêu để đạt hạng này.')
    min_order_count = fields.Integer(string='Số đơn Tối thiểu', default=0,
                                     help='Số lượng đơn hàng hoàn thành tối thiểu khách phải có để đạt hạng này.')

    ribbon_theme = fields.Selection([
        ('bg-success', 'Xanh lá'),
        ('bg-warning', 'Vàng'),
        ('bg-danger', 'Đỏ'),
        ('bg-info', 'Xanh lơ'),
        ('bg-primary', 'Tím'),
        ('bg-dark', 'Đen')
    ], string='Màu hiển thị', default='bg-success', required=True, help='Màu sắc hiển thị trên Ribbon thẻ khách hàng.')

    color = fields.Integer(
        string='Màu hiển thị Tag',
        compute='_compute_color',
        store=True,
        readonly=False,
        help='Mã màu số (0-11) dùng cho widget many2many_tags trên giao diện Odoo.'
    )

    @api.depends('ribbon_theme')
    def _compute_color(self):
        color_map = {
            'bg-success': 10,
            'bg-warning': 3,
            'bg-danger': 1,
            'bg-info': 4,
            'bg-primary': 9,
            'bg-dark': 7,
        }
        for tier in self:
            tier.color = color_map.get(tier.ribbon_theme, 0)

    condition_logic = fields.Selection([
        ('and', 'AND (Thỏa mãn cả 2)'),
        ('or', 'OR (Thỏa mãn 1 trong 2)')
    ], string='Điều kiện', default='or', required=True, help='Cách thức xét hạng: cần đạt cả 2 mốc hay chỉ 1 trong 2.')

    alert_order_margin = fields.Integer(
        string='Cảnh báo Cận biên Đơn', default=1, help='Số đơn còn thiếu tối đa để hệ thống báo nhắc nhở.')
    alert_amount_margin = fields.Float(
        string='Cảnh báo Cận biên Tiền', default=100000.0, help='Số tiền còn thiếu tối đa để hệ thống báo nhắc nhở.')

    active = fields.Boolean(
        string='Hoạt động', default=True,
        help='Bỏ chọn hoặc Lưu trữ để ngừng áp dụng hạng này. Khách hàng đang thuộc hạng bị lưu trữ sẽ tự động được phân hạng lại.'
    )

    churn_risk_weight = fields.Float(
        string='Hệ số Rủi ro Rời bỏ (M_tier)', default=1.0, digits=(3, 2),
        help='Hệ số điều biến nguy cơ rời bỏ khách hàng trong thuật toán DS-CCRE. '
             'Mặc định: Tiêu chuẩn (1.0), Thân thiết (1.1), VIP (1.25), Kim Cương/VVIP (1.4).'
    )

    def is_top_tier(self):
        """Kiểm tra xem hạng này có phải là Hạng Cao Nhất đang hoạt động (sequence nhỏ nhất) không."""
        self.ensure_one()
        if not self.active:
            return False
        top_tier = self.search([], order='sequence asc, id asc', limit=1)
        return bool(top_tier and self.id == top_tier.id and (self.min_amount > 0 or self.min_order_count > 0))

    @api.model
    def get_effective_care_tiers(self):
        """Cơ chế 2 Tầng Hybrid (Tab 2 Phase 2):
        - Tầng 2 (Quyền kiểm soát chủ động của OM): Kiểm tra cấu hình Many2many trong crm.fnb.operational.config (ir.config_parameter 'crm_fnb.birthday_care_tier_ids').
          Nếu OM đã tick chọn các hạng cụ thể, trả về đúng danh sách đó.
        - Tầng 1 (Tự động theo Sequence - Fallback): Nếu OM chưa tick chọn hạng nào, tự động lấy nhóm Top Tier (sequence <= 20) đang active.
        Tuyệt đối KHÔNG hardcode tên hạng (như 'VIP', 'Loyal', 'New' / 'Mới').
        """
        ICP = self.env['ir.config_parameter'].sudo()
        tier_ids_str = ICP.get_param('crm_fnb.birthday_care_tier_ids', '')
        if tier_ids_str:
            tier_ids = [int(x) for x in tier_ids_str.split(',') if x.strip().isdigit()]
            custom_tiers = self.browse(tier_ids).filtered(lambda t: t.active)
            if custom_tiers:
                return custom_tiers
        # Fallback Tầng 1: Lấy các hạng có sequence <= 20
        top_tiers = self.search([('sequence', '<=', 20), ('active', '=', True)], order='sequence asc')
        if not top_tiers:
            top_tier = self.search([('active', '=', True)], order='sequence asc', limit=1)
            return top_tier
        return top_tiers

    @api.model
    def _reorder_tiers_sequence(self):
        """Tự động sắp xếp và chuẩn hóa sequence (10, 20, 30...) từ Cao xuống Thấp
        dựa trên ngưỡng điều kiện (min_amount, min_order_count, condition_logic).
        """
        all_tiers = self.with_context(active_test=False).search([])
        sorted_tiers = all_tiers.sorted(
            key=lambda t: (
                0 if t.active else 1,
                -(t.min_amount or 0.0),
                -(t.min_order_count or 0),
                0 if t.condition_logic == 'and' else 1,
                t.id,
            )
        )
        for idx, tier in enumerate(sorted_tiers, start=1):
            new_seq = idx * 10
            if tier.sequence != new_seq:
                super(CRMFNBCustomerTier, tier).write({'sequence': new_seq})

    @api.model_create_multi
    def create(self, vals_list):
        records = super(CRMFNBCustomerTier, self).create(vals_list)
        self._reorder_tiers_sequence()
        if not self.env.context.get('install_mode'):
            fnb_partners = self.env['res.partner'].sudo().search([
                '|',
                ('is_fnb_customer', '=', True),
                ('fnb_customer_segment', '!=', False),
                ('is_company', '=', False),
            ])
            if fnb_partners:
                fnb_partners.action_sync_fnb_tier()
        return records

    def write(self, vals):
        # 1. Rào chắn: Không cho phép lưu trữ toàn bộ Hạng khách hàng đang hoạt động
        if 'active' in vals and not vals['active']:
            remaining_active = self.search_count([
                ('id', 'not in', self.ids),
                ('active', '=', True)
            ])
            if remaining_active == 0:
                raise UserError(_(
                    "Không thể lưu trữ toàn bộ Hạng khách hàng! Hệ thống bắt buộc phải giữ lại ít nhất 1 hạng đang hoạt động."
                ))

        # Ghi nhận các khách hàng đang thuộc hạng sắp bị Lưu trữ (active -> False)
        affected_partners = self.env['res.partner']
        if 'active' in vals and not vals['active']:
            affected_partners = self.env['res.partner'].sudo().search([
                ('fnb_customer_segment', 'in', self.ids),
                ('is_company', '=', False),
            ])

        res = super(CRMFNBCustomerTier, self).write(vals)

        # 2. Nếu có thay đổi điều kiện hoặc trạng thái hoạt động -> Chuẩn hóa lại sequence & Tái phân hạng
        trigger_fields = {'min_amount', 'min_order_count', 'condition_logic', 'active'}
        if trigger_fields.intersection(vals.keys()):
            self._reorder_tiers_sequence()
            if 'active' in vals and not vals['active'] and len(vals) == 1:
                if affected_partners:
                    affected_partners.action_sync_fnb_tier()
            else:
                fnb_partners = self.env['res.partner'].sudo().search([
                    '|',
                    ('is_fnb_customer', '=', True),
                    ('fnb_customer_segment', '!=', False),
                    ('is_company', '=', False),
                ])
                if fnb_partners:
                    fnb_partners.action_sync_fnb_tier()

        return res

    def unlink(self):
        # 1. Rào chắn: Không cho phép xóa hết toàn bộ Hạng đang hoạt động
        remaining_active = self.search_count([
            ('id', 'not in', self.ids),
            ('active', '=', True)
        ])
        if remaining_active == 0:
            raise UserError(_(
                "Không thể xóa toàn bộ Hạng khách hàng! Hệ thống bắt buộc phải giữ lại ít nhất 1 hạng đang hoạt động."
            ))

        # 2. Ghi nhận các khách hàng đang thuộc hạng sắp bị xóa để tái phân hạng ngay sau khi xóa
        affected_partners = self.env['res.partner'].sudo().search([
            ('fnb_customer_segment', 'in', self.ids),
            ('is_company', '=', False),
        ])

        res = super(CRMFNBCustomerTier, self).unlink()

        self._reorder_tiers_sequence()
        if affected_partners:
            affected_partners.action_sync_fnb_tier()

        return res
