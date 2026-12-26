import html
from markupsafe import Markup
from odoo import api, fields, models, exceptions, _


class CRMFNBCallbackWizard(models.TransientModel):
    _name = 'crm.fnb.callback.wizard'
    _description = 'Xác Nhận Kết Quả Cuộc Gọi Cứu Vãn F&B'

    ticket_id = fields.Many2one(
        'crm.fnb.ticket', string='Phiếu Ticket', required=True, readonly=True)
    ticket_code = fields.Char(related='ticket_id.code', string='Mã Vé', readonly=True)
    partner_name = fields.Char(related='ticket_id.partner_name', string='Khách Hàng', readonly=True)
    phone = fields.Char(related='ticket_id.phone', string='Số Điện Thoại', readonly=True)
    churn_risk_score = fields.Float(related='ticket_id.churn_risk_score', string='Điểm CRS', readonly=True)
    attempt_count = fields.Integer(
        related='ticket_id.callback_attempt_count', string='Số Lần Đã Gọi', readonly=True)
    attempt_display = fields.Char(
        string='Lượt Liên Hệ Hiện Tại', compute='_compute_attempt_display', readonly=True)

    @api.model
    def _get_outcome_selection(self):
        ticket_id = self.env.context.get('default_ticket_id')
        is_second_attempt = False
        if ticket_id:
            ticket = self.env['crm.fnb.ticket'].browse(ticket_id)
            if ticket.exists() and (ticket.callback_attempt_count or 0) >= 1:
                is_second_attempt = True

        if is_second_attempt:
            unreachable_label = '⚫ Vẫn không liên lạc được (Lần 2 - Chốt dừng liên hệ, không quấy rầy khách)'
        else:
            unreachable_label = '⚪ Khách chưa nhấc máy (Lần 1 - Hệ thống sẽ tự hẹn gọi lại sau 4 tiếng)'

        return [
            ('recovered', '🟢 Cứu vãn thành công (Khách chấp nhận giải pháp hòa giải)'),
            ('failed', '🔴 Khách dứt khoát từ chối (Chấm dứt gọi & Đóng phiếu; tự động báo OM nếu ca rủi ro cao)'),
            ('unreachable', unreachable_label),
        ]

    outcome = fields.Selection(
        selection='_get_outcome_selection',
        string='Kết Quả Cuộc Gọi',
        required=True,
    )

    actual_ticket_type_id = fields.Many2one(
        'crm.fnb.ticket.type', string='Nguyên Nhân Thực Tế Sau Hòa Giải',
        domain=[('active', '=', True)],
        help='Chọn lại nguyên nhân gốc rễ thực tế xác minh được qua cuộc gọi hòa giải (Món ăn, Phục vụ, Vận hành...) để chuẩn hóa Báo cáo Pareto.'
    )

    notes = fields.Text(
        string='Nội Dung Ghi Chú Cuộc Gọi', required=True,
        help='Bắt buộc ghi nhận trung thực và chi tiết nội dung cuộc gọi hòa giải.')

    @api.depends('ticket_id', 'attempt_count')
    def _compute_attempt_display(self):
        for rec in self:
            if (rec.attempt_count or 0) >= 1:
                rec.attempt_display = 'Lần gọi thứ 2 / Tối đa 2 lần (Lần gọi lại cuối cùng - Quy tắc 2-Touch)'
            else:
                rec.attempt_display = 'Lần gọi thứ 1 / Tối đa 2 lần (Quy tắc 2-Touch)'

    def action_confirm_callback(self):
        """
        Xác nhận hoàn tất cuộc gọi cứu vãn theo Quy tắc 2-Touch (Phương án 1):
        1. Kiểm tra bắt buộc có ghi chú cuộc gọi (chống bấm bừa).
        2. Hoàn tất Activity cuộc gọi hiện tại (action_done).
        3. Xử lý 3 nhánh nghiệp vụ:
           - 'recovered': Chốt callback_status='recovered', giữ Closed, đồng bộ KPI tức thì.
           - 'failed': Chốt callback_status='failed', bật is_escalated_to_om=True, tạo Activity khẩn cho OM.
           - 'unreachable':
             * Lần 1 (new_attempt == 1): Giữ callback_status='pending', tăng callback_attempt_count=1,
               tự động hẹn Activity 'Gọi lại lần 2' sau 4 tiếng.
             * Lần 2 (new_attempt >= 2): Chốt callback_status='unreachable', dừng liên hệ dứt điểm.
        """
        self.ensure_one()
        clean_notes = (self.notes or '').strip()
        if len(clean_notes) < 15:
            raise exceptions.ValidationError(_(
                "Kỷ luật vận hành: Nội dung ghi chú cuộc gọi cứu vãn quá ngắn (tối thiểu 15 ký tự)!\n"
                "Vui lòng mô tả rõ ràng thái độ của khách và phương án đã trao đổi để phục vụ kiểm toán."
            ))

        ticket = self.ticket_id
        if not ticket:
            raise exceptions.UserError(_("Không tìm thấy thông tin phiếu ticket liên quan."))

        # Hoàn tất các Activity cuộc gọi & tiếp nhận tồn đọng hiện tại của toàn bộ quản lý trên vé này
        activities = ticket.activity_ids.filtered(
            lambda a: a.activity_type_id.category == 'phonecall'
            or 'cứu vãn' in (a.summary or '').lower()
            or 'gọi lại' in (a.summary or '').lower()
            or 'hòa giải' in (a.summary or '').lower()
            or 'tiếp nhận' in (a.summary or '').lower()
            or 'call' in (a.activity_type_id.name or '').lower()
        )
        if activities:
            activities.action_done()

        new_attempt = (ticket.callback_attempt_count or 0) + 1
        user_name = html.escape(self.env.user.name or 'Nhân viên')
        notes_html = html.escape(clean_notes).replace('\n', '<br/>')

        # Tự động tiếp nhận vé (nếu vé còn ở New) và sang tên cho Quản lý thực tế bấm gọi cứu vãn
        claim_vals = {}
        if ticket.stage_code == 'new':
            in_prog = ticket._get_stage_by_role('in_progress')
            if in_prog:
                claim_vals['stage_id'] = in_prog.id
            if not ticket.acknowledge_date:
                claim_vals['acknowledge_date'] = fields.Datetime.now()
        if not self.env.user.share:
            claim_vals['user_id'] = self.env.user.id

        # NHÁNH 3A: Không liên lạc được ở LẦN GỌI ĐẦU TIÊN -> Tự động hẹn gọi lại lần 2 sau 4h
        if self.outcome == 'unreachable' and new_attempt == 1:
            vals_attempt1 = {
                'callback_status': 'pending',
                'callback_notes': clean_notes,
                'callback_attempt_count': 1,
            }
            vals_attempt1.update(claim_vals)
            ticket.with_context(
                skip_closing_notification=True,
                skip_readonly_discipline=True,
                skip_stage_discipline=True
            ).write(vals_attempt1)
            ticket._schedule_retry_callback_activity(notes=clean_notes)

            chatter_body = Markup(
                "<div style='border-left: 4px solid #d97706; padding-left: 12px; margin: 4px 0;'>"
                "📞 <b>GHI NHẬN CUỘC GỌI CỨU VÃN (LẦN 1/2 - KHÁCH CHƯA NHẤC MÁY):</b><br/>"
                "• <b>Kết quả:</b> <span style='font-weight: bold; color: #d97706;'>⚪ Khách chưa nhấc máy (Lần 1)</span><br/>"
                "• <b>Người thực hiện:</b> %s<br/>"
                "• <b>Hướng xử lý tự động:</b> Hệ thống đã tự động lên lịch <b>Gọi lại lần 2 sau 4 giờ</b> (tuân thủ khung giờ lịch sự).<br/>"
                "• <b>Ghi chú lần 1:</b><br/>"
                "<div style='background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; padding: 8px 12px; margin-top: 4px; font-style: italic;'>"
                "%s"
                "</div>"
                "</div>"
            ) % (user_name, Markup(notes_html))
            ticket.message_post(body=chatter_body, subtype_xmlid='mail.mt_note')
            return {'type': 'ir.actions.act_window_close'}

        # CÁC NHÁNH CHỐT DỨT ĐIỂM (recovered, failed, hoặc unreachable ở Lần 2)
        now = fields.Datetime.now()
        ticket_vals_to_write = {
            'callback_status': self.outcome,
            'callback_notes': clean_notes,
            'callback_attempt_count': new_attempt,
        }
        ticket_vals_to_write.update(claim_vals)
        reclassified_text = ""
        if self.outcome != 'unreachable' and self.actual_ticket_type_id and self.actual_ticket_type_id != ticket.ticket_type_id:
            ticket_vals_to_write['ticket_type_id'] = self.actual_ticket_type_id.id
            reclassified_text = f"<br/>• <b>Phân loại nguyên nhân thực tế:</b> <span style='font-weight: 600; color: #2563eb;'>{html.escape(self.actual_ticket_type_id.name)}</span>"

        # TỰ ĐỘNG ĐÓNG VÉ (AUTO-CLOSE) CHO CÁC NHÁNH KẾT THÚC DỨT ĐIỂM
        stage_closed = ticket._get_stage_by_role('closed')
        if stage_closed and not ticket.stage_id.is_closed:
            if self.outcome == 'recovered':
                ticket_vals_to_write.update({
                    'stage_id': stage_closed.id,
                    'resolved_date': now,
                    'close_date': now,
                    'closing_action_taken': 'direct_closed',
                    'resolution_notes': f"Cứu vãn thành công: {clean_notes}",
                })
            elif self.outcome == 'failed':
                ticket_vals_to_write.update({
                    'stage_id': stage_closed.id,
                    'resolved_date': now,
                    'close_date': now,
                    'closing_action_taken': 'direct_closed',
                    'resolution_notes': f"Cứu vãn thất bại — khách từ chối giải pháp: {clean_notes}",
                })
            elif self.outcome == 'unreachable' and new_attempt >= 2:
                ticket_vals_to_write.update({
                    'stage_id': stage_closed.id,
                    'resolved_date': now,
                    'close_date': now,
                    'closing_action_taken': 'direct_closed',
                    'resolution_notes': f"Đã thực hiện đủ 2 lần gọi theo quy tắc 2-Touch nhưng khách không nghe máy: {clean_notes}",
                })

        ticket.with_context(
            skip_closing_notification=True,
            skip_readonly_discipline=True,
            skip_stage_discipline=True
        ).write(ticket_vals_to_write)

        # Quét sạch Zombie Activities nếu vé đã vào Closed (chạy TRƯỚC khi tạo To-Do Selective Escalation)
        if ticket.stage_code == 'closed' or ticket.stage_id.is_closed:
            ticket.activity_ids.action_done()

        # Nếu khách dứt khoát từ chối -> Áp dụng Selective Escalation lên OM (Tầng A vs Tầng B)
        escalation_results = {}
        if self.outcome == 'failed':
            escalation_results = ticket._escalate_failed_callback_to_om(notes=clean_notes) or {}

        escalation_info = escalation_results.get(ticket.id, {})
        if self.outcome == 'failed':
            if escalation_info.get('escalated'):
                reasons_str = '; '.join(escalation_info.get('reasons') or [])
                failed_title = '🔴 Khách dứt khoát từ chối (failed) — Đã đóng phiếu & Leo thang khẩn cấp OM (Tầng A)'
                failed_desc = (
                    'Khách không chấp nhận giải pháp. Phiếu đã tự động đóng theo quy tắc 1-Round Recovery '
                    'và kích hoạt báo động đỏ lên Giám đốc Vận hành (OM)'
                    + (f' (Lý do: {reasons_str}).' if reasons_str else '.')
                )
            else:
                failed_title = '🔴 Khách dứt khoát từ chối (failed) — Đã đóng phiếu dứt điểm (Tầng B)'
                failed_desc = (
                    'Khách không chấp nhận giải pháp. Phiếu đã tự động đóng dứt điểm theo nguyên tắc 1-Round Recovery '
                    '(ca phổ thông — không làm phiền OM từng ca, dữ liệu được tổng hợp vào KPI tỷ lệ cứu vãn chi nhánh).'
                )
        else:
            failed_title = ''
            failed_desc = ''

        outcome_labels = {
            'recovered': (
                '🟢 Cứu vãn thành công (recovered)',
                '#16a34a',
                'Khách hàng chấp nhận giải pháp hòa giải, giữ chân khách thành công.',
            ),
            'failed': (
                failed_title,
                '#dc2626',
                failed_desc,
            ),
            'unreachable': (
                '⚫ Không liên lạc được sau 2 lần gọi (unreachable)',
                '#64748b',
                'Đã thực hiện đủ 2 lần gọi theo Quy tắc 2-Touch nhưng khách không bắt máy. Đóng hoạt động cứu vãn để tránh quấy rầy khách và bảo vệ SLA chi nhánh.',
            ),
        }
        title, color, desc = outcome_labels.get(
            self.outcome, ('Xác nhận cuộc gọi', '#000000', '')
        )

        chatter_body = Markup(
            "<div style='border-left: 4px solid %s; padding-left: 12px; margin: 4px 0;'>"
            "📞 <b>GHI NHẬN KẾT QUẢ CUỘC GỌI CỨU VÃN (LẦN %s/2):</b><br/>"
            "• <b>Kết quả:</b> <span style='font-weight: bold; color: %s;'>%s</span><br/>"
            "• <b>Người thực hiện:</b> %s%s<br/>"
            "• <b>Đánh giá &amp; Xử lý:</b> %s<br/>"
            "• <b>Chi tiết trao đổi:</b><br/>"
            "<div style='background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 8px 12px; margin-top: 4px; font-style: italic;'>"
            "%s"
            "</div>"
            "<div style='font-size: 11.5px; color: #64748b; margin-top: 6px;'>"
            "🛡️ <i>Quy tắc chăm sóc dứt điểm: Phiếu giữ nguyên trạng thái Đã đóng để tránh làm phiền khách hàng thêm.</i>"
            "</div>"
            "</div>"
        ) % (color, new_attempt, color, title, user_name, Markup(reclassified_text), desc, Markup(notes_html))

        ticket.message_post(body=chatter_body, subtype_xmlid='mail.mt_note')

        # Kích hoạt tính toán lại KPI Tỷ Lệ Cứu Vãn theo thời gian thực (Real-time Sync)
        self.env['crm.fnb.kpi.target'].sudo().refresh_kpi_for_event(
            metrics='recovery_rate',
            branch_ids=[ticket.branch_id.id] if ticket.branch_id else None,
            dates=fields.Date.context_today(self)
        )

        return {'type': 'ir.actions.act_window_close'}
