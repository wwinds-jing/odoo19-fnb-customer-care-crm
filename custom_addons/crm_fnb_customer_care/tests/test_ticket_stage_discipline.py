from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install', 'fnb_day1')
class TestTicketStageDiscipline(TransactionCase):
    """Phase 1 - Ngày 1: Kỷ luật 4 giai đoạn, MTTA, Bộ mã tự sinh & chống báo động giả / chống dời lịch hẹn.
    Mỗi test chạy trong transaction riêng và tự rollback -> không để lại dữ liệu rác."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Ticket = cls.env['crm.fnb.ticket'].with_context(skip_closing_notification=True)
        cls.stage_new = cls.env.ref('crm_fnb_customer_care.stage_new')
        cls.stage_in_progress = cls.env.ref('crm_fnb_customer_care.stage_in_progress')
        cls.stage_resolved = cls.env.ref('crm_fnb_customer_care.stage_resolved')
        cls.stage_closed = cls.env.ref('crm_fnb_customer_care.stage_closed')
        cls.ticket_type = cls.env['crm.fnb.ticket.type'].create({
            'name': 'Day1 Test - Khiếu nại món ăn',
            'sla_hours': 4,
        })
        cls.call_type = cls.env.ref('mail.mail_activity_data_call')

    def _new_ticket(self, name='Day1 Test Ticket'):
        ticket = self.Ticket.create({
            'name': name,
            'partner_name': 'Khách Test Day1',
            'phone': '0909000111',
            'ticket_type_id': self.ticket_type.id,
        })
        self.assertEqual(ticket.stage_id, self.stage_new)
        self.assertEqual(ticket.stage_code, 'new')
        self.assertTrue(ticket.code and ticket.code.startswith('TK-'))
        return ticket

    def _backdate(self, ticket, **cols):
        """Ghi đè trực tiếp các cột thời gian (create_date / sla_deadline) để mô phỏng thời gian trôi."""
        sets = ', '.join(f"{col} = %s" for col in cols)
        self.env.cr.execute(f"UPDATE crm_fnb_ticket SET {sets} WHERE id = %s", (*cols.values(), ticket.id))
        ticket.invalidate_recordset()

    # ---------------- TC-SEQ-01: Bộ mã tự sinh & Preview trên màn hình New ----------------
    def test_tc_seq_01_auto_sequences_and_preview(self):
        d1 = self.Ticket.default_get(['code', 'name'])
        d2 = self.Ticket.default_get(['code', 'name'])
        self.assertTrue(d1.get('code', '').startswith('TK-'))
        self.assertEqual(d1['code'], d2['code'], "Preview trên màn hình New không được làm nhảy số")

        ticket = self._new_ticket('Vé kiểm tra mã tự sinh')
        self.assertEqual(ticket.code, d1['code'])
        self.assertIn(ticket.code, ticket.display_name)

        partner = self.env['res.partner'].with_context(default_is_fnb_customer=True).create({
            'name': 'Khách F&B Mới',
            'phone': '0987654321',
            'is_fnb_customer': True,
        })
        self.assertTrue(partner.fnb_customer_code and partner.fnb_customer_code.startswith('KH-'))

        ar = self.env['crm.fnb.archive.request'].create({
            'ticket_id': ticket.id,
            'reason': 'Test mã AR-xxxxx',
        })
        self.assertTrue(ar.name and ar.name.startswith('AR-'))

    # ---------------- TC-STG-01: Tiếp nhận kép & MTTA ----------------
    def test_tc_stg_01_acknowledge_button_records_mtta(self):
        ticket = self._new_ticket()
        self._backdate(ticket, create_date=fields.Datetime.now() - timedelta(minutes=30))

        ticket.action_acknowledge()

        self.assertEqual(ticket.stage_id, self.stage_in_progress)
        self.assertTrue(ticket.acknowledge_date)
        self.assertAlmostEqual(ticket.mtta_minutes, 30.0, delta=1.0)
        self.assertTrue(any('tiếp nhận xử lý' in (m.body or '') for m in ticket.message_ids),
                        "Chatter phải có log tiếp nhận")

    def test_tc_stg_01_kanban_drag_records_mtta(self):
        ticket = self._new_ticket()
        ticket.write({'stage_id': self.stage_in_progress.id})  # mô phỏng kéo thả Kanban
        self.assertTrue(ticket.acknowledge_date)
        first_ack = ticket.acknowledge_date

        # Quay lại New rồi tiếp nhận lần 2 -> giữ nguyên mốc tiếp nhận đầu tiên
        ticket.write({'stage_id': self.stage_new.id})
        ticket.write({'stage_id': self.stage_in_progress.id})
        self.assertEqual(ticket.acknowledge_date, first_ack)

    # ---------------- TC-STG-02: Chặn nhảy cóc ----------------
    def test_tc_stg_02_block_new_to_closed(self):
        ticket = self._new_ticket()
        with self.assertRaises(UserError):
            ticket.write({'stage_id': self.stage_closed.id, 'resolution_notes': 'Có ghi chú vẫn bị chặn'})
        with self.assertRaises(UserError):
            ticket.write({'stage_id': self.stage_resolved.id, 'resolution_notes': 'Có ghi chú vẫn bị chặn'})
        self.assertEqual(ticket.stage_id, self.stage_new)

    # ---------------- TC-STG-03: Bắt buộc Phương án xử lý ----------------
    def test_tc_stg_03_resolve_requires_notes(self):
        ticket = self._new_ticket()
        ticket.action_acknowledge()

        with self.assertRaises(ValidationError):
            ticket.action_resolve()
        ticket.resolution_notes = '   '
        with self.assertRaises(ValidationError):
            ticket.action_resolve()
        # Kéo thẳng In Progress -> Closed khi chưa có ghi chú cũng bị chặn
        with self.assertRaises(ValidationError):
            ticket.write({'stage_id': self.stage_closed.id})

        ticket.activity_schedule('mail.mail_activity_data_todo', user_id=self.env.user.id,
                                 summary='Việc tồn đọng')
        ticket.resolution_notes = 'Đã xin lỗi khách và đổi món mới.'
        ticket.action_resolve()

        self.assertEqual(ticket.stage_id, self.stage_resolved)
        self.assertTrue(ticket.resolved_date)
        self.assertFalse(ticket.activity_ids, "Activity tồn đọng phải được đánh dấu hoàn tất")

    def test_tc_stg_03_notes_and_stage_in_same_write(self):
        """Form bấm statusbar khi đang sửa: notes và stage đi chung 1 lệnh write."""
        ticket = self._new_ticket()
        ticket.action_acknowledge()
        ticket.write({'stage_id': self.stage_resolved.id, 'resolution_notes': 'Hoàn tiền 50%.'})
        self.assertEqual(ticket.stage_id, self.stage_resolved)
        self.assertTrue(ticket.resolved_date)

    # ---------------- TC-APPT-01: Lịch hẹn hoãn leo thang & Chống dời lịch liên tục ----------------
    def test_tc_appt_01_scheduled_call_and_anti_gaming(self):
        past = fields.Datetime.now() - timedelta(hours=1)
        today = self.Ticket._get_vn_today()

        with_call = self._new_ticket('Day1 - Có lịch hẹn')
        with_call.action_acknowledge()
        act = with_call.activity_schedule(activity_type_id=self.call_type.id, user_id=self.env.user.id,
                                          date_deadline=today, summary='Gọi lại khách 20:00')
        self.assertEqual(with_call.grace_call_deadline, today)

        # Chống dời lịch hẹn liên tục sang ngày khác sau khi đã khóa grace_call_deadline
        with self.assertRaises(ValidationError):
            act.write({'date_deadline': today + timedelta(days=1)})

        # Chặn đặt lịch hẹn xa quá +1 ngày ngay từ lần đầu
        far_ticket = self._new_ticket('Day1 - Hẹn quá xa')
        far_ticket.action_acknowledge()
        with self.assertRaises(ValidationError):
            far_ticket.activity_schedule(activity_type_id=self.call_type.id, user_id=self.env.user.id,
                                         date_deadline=today + timedelta(days=3), summary='Hẹn 3 ngày nữa')

        expired_call = self._new_ticket('Day1 - Lịch hẹn đã quá hạn')
        expired_call.action_acknowledge()
        expired_call.with_context(skip_fnb_call_limit=True).activity_schedule(
            activity_type_id=self.call_type.id, user_id=self.env.user.id,
            date_deadline=today - timedelta(days=1), summary='Hẹn gọi hôm qua'
        )
        no_call = self._new_ticket('Day1 - Không lịch hẹn')
        no_call.action_acknowledge()
        self.env.flush_all()
        for t in (with_call, expired_call, no_call):
            self.env.cr.execute("UPDATE crm_fnb_ticket SET sla_deadline = %s WHERE id = %s", (past, t.id))
            t.invalidate_recordset(['sla_deadline'])

        self.assertTrue(with_call.has_scheduled_call)
        self.assertFalse(expired_call.has_scheduled_call, "Lịch hẹn đã quá hạn không được hoãn còi")
        self.assertFalse(no_call.has_scheduled_call)

        # Chạy dưới quyền OdooBot (tz=False) để kiểm tra chống lệch múi giờ 0h-7h sáng
        root_user = self.env.ref('base.user_root')
        self.Ticket.with_user(root_user).with_context(tz=False)._cron_escalate_overdue_tickets()

        self.assertFalse(with_call.is_escalated_to_om)
        self.assertTrue(expired_call.is_escalated_to_om)
        self.assertTrue(no_call.is_escalated_to_om)

        # Chạy lại cron không được bắn lặp
        activity_count = len(no_call.activity_ids)
        self.Ticket._cron_escalate_overdue_tickets()
        self.assertEqual(len(no_call.activity_ids), activity_count)
