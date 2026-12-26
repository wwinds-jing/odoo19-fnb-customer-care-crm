# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    fnb_courtesy_freeze_enabled = fields.Boolean(
        string="Bật Đóng Băng Cuộc Gọi Ban Đêm (Courtesy Night Freeze)",
        default=True,
        config_parameter='crm_fnb.courtesy_freeze_enabled',
        help="Tự động tạm dừng đếm ngược SLA cuộc gọi cứu vãn trong khung giờ ban đêm để tránh làm phiền khách hàng."
    )
    fnb_courtesy_freeze_start = fields.Float(
        string="Giờ Bắt Đầu Đóng Băng (Tối)",
        default=21.0,
        config_parameter='crm_fnb.courtesy_freeze_start',
        help="Mốc thời gian bắt đầu đóng băng (Ví dụ: 21.0 tương đương 21:00 tối)."
    )
    fnb_courtesy_freeze_end = fields.Float(
        string="Giờ Kết Thúc Đóng Băng (Sáng)",
        default=8.5,
        config_parameter='crm_fnb.courtesy_freeze_end',
        help="Mốc thời gian kết thúc đóng băng và tiếp tục tính SLA (Ví dụ: 8.5 tương đương 08:30 sáng hôm sau)."
    )
    fnb_auto_create_customer_from_survey = fields.Boolean(
        string="Tự Động Tạo Khách Hàng F&B Từ Khảo Sát",
        default=True,
        config_parameter='crm_fnb.auto_create_customer_from_survey',
        help="Tự động tạo hồ sơ khách hàng res.partner mới khi khách hàng gửi khảo sát có số điện thoại hoặc email hợp lệ."
    )

    def _is_fnb_om_or_admin(self):
        return (
            self.env.user.has_group('crm_fnb_customer_care.group_fnb_om')
            or self.env.user.has_group('crm_fnb_customer_care.group_fnb_admin')
        )

    def _compute_display_name(self):
        if self._is_fnb_om_or_admin():
            return super(ResConfigSettings, self.sudo())._compute_display_name()
        return super()._compute_display_name()

    @api.model
    def default_get(self, fields_list):
        if self._is_fnb_om_or_admin():
            return super(ResConfigSettings, self.sudo()).default_get(fields_list)
        return super().default_get(fields_list)

    def onchange(self, values, field_names, fields_spec):
        if self._is_fnb_om_or_admin():
            return super(ResConfigSettings, self.sudo()).onchange(values, field_names, fields_spec)
        return super().onchange(values, field_names, fields_spec)

    @api.model_create_multi
    def create(self, vals_list):
        if self._is_fnb_om_or_admin():
            return super(ResConfigSettings, self.sudo()).create(vals_list)
        return super().create(vals_list)

    def execute(self):
        if self._is_fnb_om_or_admin():
            return super(ResConfigSettings, self.sudo()).execute()
        return super().execute()

    def cancel(self):
        if self._is_fnb_om_or_admin():
            return super(ResConfigSettings, self.sudo()).cancel()
        return super().cancel()


