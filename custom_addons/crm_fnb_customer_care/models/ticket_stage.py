from odoo import models, fields  # type: ignore[import-not-found]


class CRMFNBTicketStage(models.Model):
    _name = 'crm.fnb.ticket.stage'
    _description = 'F&B Ticket Stage'
    _order = 'sequence, id'

    name = fields.Char(string='Tên Giai đoạn', required=True, translate=True,
                       help='Tên của bước xử lý trong quy trình (Vd: Mới, Đang xử lý, Hoàn thành).')
    sequence = fields.Integer(
        string='Thứ tự', default=10, help='Thứ tự hiển thị trên giao diện Kanban.')
    is_closed = fields.Boolean(string='Là Giai đoạn Đóng', default=False,
                               help='Đánh dấu các vé ở giai đoạn này đã được giải quyết (Đóng). Khi chuyển sang giai đoạn này, vé sẽ tự động cập nhật Ngày đóng.')
    fold = fields.Boolean(string='Thu gọn', default=False,
                          help='Thu gọn cột này trong giao diện Kanban.')
