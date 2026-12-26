from odoo import models, fields  # type: ignore[reportMissingImports]

GENERAL_RESOLUTION_KEYWORDS = [
    'Quản lý trực tiếp xin lỗi và lắng nghe khách',
    'Đổi mới / làm lại món đạt chuẩn ngay',
    'Miễn phí / giảm trừ món gặp sự cố',
    'Kiểm tra, chấn chỉnh quy trình ca làm việc',
    'Gọi điện / nhắn tin phản hồi kết quả cho khách',
    'Hướng dẫn / giải thích rõ chính sách cho khách',
    'Ghi nhận cải thiện chất lượng vận hành nội bộ',
]


class CRMFNBTicketType(models.Model):
    _name = 'crm.fnb.ticket.type'
    _description = 'F&B Ticket Type'
    _order = 'sequence, name'

    # Tên loại yêu cầu (VD: Vệ sinh, Thái độ phục vụ, Đồ uống...)
    name = fields.Char(string='Tên Loại Yêu cầu', required=True, translate=True,
                       help='Tên phân loại phản ánh (Vd: Vệ sinh, Đồ uống, Thái độ phục vụ).')

    # Mã định danh kỹ thuật (VD: qr_feedback, complaint_food...)
    code = fields.Char(string='Mã Loại Vé', index=True, copy=False,
                       help='Mã định danh nội bộ dùng cho logic hệ thống và tích hợp API.')

    # Sắp xếp thứ tự hiển thị
    sequence = fields.Integer(
        string='Thứ tự', default=10, help='Xác định vị trí hiển thị trên danh sách.')

    # Mô tả thêm
    description = fields.Text(
        string='Mô tả', help='Chi tiết cụ thể về loại yêu cầu này.')

    # Số giờ SLA mặc định cho từng loại yêu cầu
    sla_hours = fields.Float(string='Giờ SLA', default=24.0,
                             help='Thời gian quy định xử lý cho loại vé này (Tính bằng giờ). Hệ thống sẽ tự động cộng giờ này vào thời điểm tạo để ra Hạn chót (SLA Deadline).')

    # Gói Ngày 2: Phân luồng đóng vé theo ngữ cảnh
    action_on_close = fields.Selection([
        ('send_survey', 'Gửi Khảo Sát Hài Lòng (CSAT & NPS)'),
        ('send_thank_you', 'Gửi Thư Cảm Ơn Tri Ân (Không khảo sát)'),
        ('none', 'Đóng Trực Tiếp (Sự vụ nội bộ / Không gửi mail)'),
    ], string='Hành động khi Giải quyết (Resolved)', required=True, default='send_survey',
       help='Quy định cách hệ thống phản hồi khách hàng khi vé chuyển sang Đã giải quyết:\n'
            '- Gửi Khảo Sát: Dành cho Khiếu nại/Sự cố (nếu khách không có email sẽ tự đóng vé).\n'
            '- Gửi Thư Cảm Ơn: Dành cho Khen ngợi/Góp ý tích cực.\n'
            '- Đóng Trực Tiếp: Dành cho Sự cố kỹ thuật/nội bộ.')

    survey_template_id = fields.Many2one(
        'crm.fnb.survey.template', string='Mẫu Khảo Sát / Thư Tri Ân Riêng',
        ondelete='set null',
        help='Nếu để trống, hệ thống tự động chọn mẫu theo ngữ cảnh kênh hoặc mẫu mặc định (Fallback EC-03).')

    incident_severity_weight = fields.Float(
        string='Hệ số Nghiêm trọng (M_severity)', default=1.0, digits=(3, 2),
        help='Hệ số nhân điều biến mức độ nghiêm trọng của sự cố trong thuật toán DS-CCRE Ngày 3. '
             'Gợi ý: 1.0 (Nhẹ/Khăn lạnh/Đá tan), 1.1 (Ra món chậm >30p/Nhầm món), '
             '1.2 (Món nguội/mặn/dai), 1.3 (Dị vật/Vệ sinh/Thái độ cãi khách).')

    resolution_keywords = fields.Text(
        string='Từ khóa Phương án Xử lý gợi ý',
        help='Danh sách các phương án xử lý gợi ý cho loại vé này (mỗi dòng 1 phương án). '
             'Nếu để trống, hệ thống sẽ tự động fallback về bộ từ điển phương án xử lý chung.'
    )

    # Trạng thái hoạt động (Dùng để lưu trữ thay vì xóa hẳn)
    active = fields.Boolean(string='Hoạt động', default=True,
                            help='Bỏ chọn để ngừng sử dụng loại yêu cầu này.')

    def get_resolution_keywords_list(self):
        """Trả về danh sách từ khóa phương án xử lý cho loại vé hiện tại; fallback về bộ tổng nếu để trống."""
        if not self:
            return list(GENERAL_RESOLUTION_KEYWORDS)
        rec = self[:1]
        raw = (rec.resolution_keywords or '').strip()
        if not raw:
            return list(GENERAL_RESOLUTION_KEYWORDS)
        lines = [line.strip() for line in raw.splitlines() if line.strip()]
        return lines if lines else list(GENERAL_RESOLUTION_KEYWORDS)
