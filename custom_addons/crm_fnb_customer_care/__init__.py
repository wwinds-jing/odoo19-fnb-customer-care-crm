from . import controllers
from . import models
from . import wizard


def post_init_hook(env):
    """
    Hook chạy sau khi cài đặt/cập nhật module.
    Mục đích: Đánh giá và cập nhật hạng động cho các khách hàng cũ dựa trên lịch sử mua hàng,
    đồng thời cấp mã tự sinh bù cho các bản ghi chưa có mã, và khởi tạo cấu hình vận hành F&B.
    """
    env['crm.fnb.customer.tier']._reorder_tiers_sequence()
    env['res.partner'].search([])._compute_is_internal_user()
    env['res.partner']._cron_upgrade_customer_tiers()
    env['crm.fnb.ticket']._backfill_all_fnb_sequences()
    env['crm.fnb.operational.config']._init_default_operational_config()
