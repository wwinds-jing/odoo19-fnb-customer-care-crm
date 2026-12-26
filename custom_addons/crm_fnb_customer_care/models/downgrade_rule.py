from odoo import models, fields # type: ignore[import-not-found]


class CRMFNBDowngradeRule(models.Model):
    _name = 'crm.fnb.downgrade.rule'
    _description = 'F&B Customer Downgrade Rule'

    inactive_months = fields.Integer(string='Số tháng Không hoạt động', required=True,
                                     default=6, help='Số tháng liên tiếp khách hàng không phát sinh giao dịch mới.')
    action_type = fields.Selection([
        ('down_1_level', 'Tụt 1 hạng'),
        ('reset_to_new', 'Về hạng thấp nhất')
    ], string='Hành động', default='down_1_level', required=True, help='Hình thức hạ hạng sẽ được tự động áp dụng (do Cronjob chạy hàng đêm).')
    
    # Điểm 2.3 (Tab 2 Phase 2): Cảnh báo sớm trước khi rớt hạng 1 tháng (30 ngày)
    warning_days_before = fields.Integer(
        string='Báo trước (ngày)', default=30,
        help='Số ngày gửi email cảnh báo giữ chân trước khi chạm ngưỡng rớt hạng (Mặc định: 30 ngày).'
    )
    warning_mail_template_id = fields.Many2one(
        'mail.template', string='Mẫu Email Cảnh Báo',
        help='Mẫu email gửi nhắc nhở giữ chân khách hàng trước khi chạm ngưỡng rớt hạng.'
    )
    
    active = fields.Boolean(string='Hoạt động', default=True,
                            help='Bỏ chọn hoặc Lưu trữ để tạm ngưng áp dụng luật hạ hạng này.')
