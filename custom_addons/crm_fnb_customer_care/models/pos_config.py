from odoo import models, fields  # type: ignore[reportMissingImports]
from odoo.tools import SQL  # type: ignore[reportMissingImports]


class PosConfig(models.Model):
    _inherit = 'pos.config'

    fnb_branch_id = fields.Many2one('fnb.branch', string="Chi nhánh F&B",
                                    help='Chọn chi nhánh quản lý điểm bán này để liên kết với các khiếu nại.')

    def _get_limited_partner_count(self):
        """Mặc định nạp tối thiểu 500 khách hàng F&B để bao phủ toàn bộ tập hội viên hiện hữu khi mở phiên POS."""
        return max(super()._get_limited_partner_count(), 500)

    def get_limited_partners_loading(self, offset=0):
        """Lọc sẵn khách hàng hợp lệ ngay từ truy vấn SQL (loại nhân viên nội bộ & công ty ngoài F&B)
        để không lãng phí slot tải đầu và ưu tiên khách đang cần chăm sóc ngầm / khách có nhiều đơn POS.
        """
        company_id = self.company_id.id or self.env.company.id
        return self.env.execute_query(SQL("""
            WITH pm AS (
                SELECT partner_id, COUNT(partner_id) AS order_count
                FROM pos_order
                GROUP BY partner_id
            )
            SELECT partner.id
            FROM res_partner AS partner
            LEFT JOIN pm ON partner.id = pm.partner_id
            WHERE COALESCE(partner.active, TRUE) = TRUE
              AND (partner.company_id = %s OR partner.company_id IS NULL)
              AND (COALESCE(partner.is_company, FALSE) = FALSE OR COALESCE(partner.is_fnb_customer, FALSE) = TRUE)
              AND NOT EXISTS (
                  SELECT 1 FROM res_users u
                  WHERE u.partner_id = partner.id AND COALESCE(u.share, FALSE) = FALSE
              )
            ORDER BY COALESCE(partner.fnb_vip_silent_care, FALSE) DESC,
                     COALESCE(partner.is_fnb_customer, FALSE) DESC,
                     COALESCE(pm.order_count, 0) DESC,
                     partner.id DESC
            LIMIT %s OFFSET %s;
        """, company_id, self._get_limited_partner_count(), offset))
