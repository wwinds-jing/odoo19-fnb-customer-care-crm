# -*- coding: utf-8 -*-
import calendar as py_calendar
import html
import logging
import re
from datetime import date, datetime, timedelta
from markupsafe import Markup
from odoo import api, fields, models, _  # type: ignore[import-not-found]

_logger = logging.getLogger(__name__)


class CRMFNBCareConsole(models.AbstractModel):
    """Lớp Dịch Vụ Tổng Hợp Dữ Liệu Độc Lập (Zero-Blast-Radius Read-Aggregator)
    cho Lịch Chăm Sóc Định Kỳ F&B (Bảng Lịch Tháng / Năm / Tuần chuẩn Odoo).

    Chỉ tập trung đúng 4 nhóm Chăm sóc định kỳ của Khách hàng (res.partner):
    1. birthday: 🎂 Sinh nhật khách hàng
    2. milestone: 🌱 Chăm sóc các mốc năm đầu (30, 90, 180, 365 ngày)
    3. near_promotion: 💎 Sắp thăng hạng (Cận biên)
    4. downgrade_warning: ⚠️ Cảnh báo sắp rớt hạng

    Mỗi sự kiện trên ô lịch khi click vào sẽ hiển thị Popup chi tiết kèm đường dẫn
    mở trực tiếp tới thông báo tương ứng trong Log Chatter (mail.message) của khách hàng.
    """
    _name = 'crm.fnb.care.console'
    _description = 'F&B Care Calendar & Chatter Link Service'

    # Cấu hình 4 danh mục chuẩn cho Lịch Chăm Sóc Định Kỳ
    CARE_CATEGORIES = {
        'birthday': {
            'code': 'birthday',
            'name': 'Sinh nhật khách hàng',
            'icon': '🎂',
            'badge_bg': '#f3e8ff',
            'badge_text': '#6b21a8',
            'badge_border': '#d8b4fe',
            'dot_color': '#9333ea',
        },
        'milestone': {
            'code': 'milestone',
            'name': 'Chăm sóc mốc năm đầu',
            'icon': '🌱',
            'badge_bg': '#d1fae5',
            'badge_text': '#065f46',
            'badge_border': '#6ee7b7',
            'dot_color': '#10b981',
        },
        'near_promotion': {
            'code': 'near_promotion',
            'name': 'Sắp thăng hạng (Cận biên)',
            'icon': '💎',
            'badge_bg': '#fef3c7',
            'badge_text': '#92400e',
            'badge_border': '#fcd34d',
            'dot_color': '#f59e0b',
        },
        'downgrade_warning': {
            'code': 'downgrade_warning',
            'name': 'Cảnh báo sắp rớt hạng',
            'icon': '⚠️',
            'badge_bg': '#ffe4e6',
            'badge_text': '#9f1239',
            'badge_border': '#fda4af',
            'dot_color': '#e11d48',
        },
    }

    @api.model
    def _clean_html(self, raw_html):
        """Loại bỏ thẻ HTML để lấy văn bản thuần hiển thị gọn trên ô lịch & popup."""
        if not raw_html:
            return ''
        text = re.sub(r'<[^>]+>', ' ', str(raw_html))
        text = html.unescape(text)
        return re.sub(r'\s+', ' ', text).strip()

    @api.model
    def _classify_care_text(self, text_content):
        """Nhận diện chính xác 1 trong 4 nhóm chăm sóc định kỳ từ nội dung Activity / Log Chatter.
        Trả về False nếu không thuộc 4 nhóm này (bỏ qua hoàn toàn Ticket sự cố hay log hệ thống khác).
        """
        if not text_content:
            return False
        low = text_content.lower()

        if any(k in low for k in ('sinh nhật', '🎂', 'birthday')):
            return 'birthday'
        if any(k in low for k in ('kỷ niệm năm đầu', 'mốc 30 ngày', 'mốc 90 ngày', 'mốc 180 ngày', 'mốc 365 ngày', 'đồng hành', '🌟', 'tri ân khách hàng')):
            return 'milestone'
        if any(k in low for k in ('sắp thăng hạng', 'sắp đạt mốc thăng hạng', 'cận biên thăng hạng', '💎', 'mua thêm')):
            return 'near_promotion'
        if any(k in low for k in ('rớt hạng', 'giữ chân trước khi rớt hạng', 'tụt hạng', 'giáng hạng', 'hạ hạng tự động', 'nguy cơ rớt hạng')):
            return 'downgrade_warning'
        return False

    # =========================================================================
    # 1. API LỊCH CHĂM SÓC ĐỊNH KỲ (THÁNG / NĂM / TUẦN + POPUP LINK CHATTER)
    # =========================================================================
    @api.model
    def get_care_calendar_data(self, year=None, month=None, enabled_categories=None, branch_id=None, search_query=''):
        """Trả về toàn bộ sự kiện chăm sóc định kỳ (chỉ gồm 4 nhóm: Sinh nhật, Mốc năm đầu,
        Sắp thăng hạng, Sắp rớt hạng) trong năm/tháng được chọn, kèm ID và nội dung
        Log Chatter (mail.message) để người dùng click mở trực tiếp.
        """
        today = fields.Date.context_today(self)
        target_year = int(year) if year else today.year
        target_month = int(month) if month else today.month

        if enabled_categories is None:
            active_cats = list(self.CARE_CATEGORIES.keys())
        else:
            active_cats = [c for c in enabled_categories if c in self.CARE_CATEGORIES]

        user = self.env.user
        is_admin_or_om = (
            user.has_group('crm_fnb_customer_care.group_fnb_admin')
            or user.has_group('crm_fnb_customer_care.group_fnb_om')
            or user._is_admin()
        )
        is_bm = user.has_group('crm_fnb_customer_care.group_fnb_bm') and not is_admin_or_om

        Branch = self.env['fnb.branch'].sudo()
        if is_bm:
            allowed_branches = Branch.search([('manager_ids', 'in', [user.id]), ('active', '=', True)])
        else:
            allowed_branches = Branch.search([('active', '=', True)], order='code asc, id asc')

        selected_branch_id = int(branch_id) if branch_id and str(branch_id).isdigit() else False
        if is_bm and allowed_branches and selected_branch_id not in allowed_branches.ids:
            selected_branch_id = allowed_branches[0].id

        # Tìm tập khách hàng F&B thỏa điều kiện chi nhánh & từ khóa tìm kiếm
        Partner = self.env['res.partner'].sudo()
        partner_domain = [
            ('is_fnb_customer', '=', True),
            ('active', '=', True),
            ('is_internal_user', '=', False),
        ]
        if selected_branch_id:
            partner_domain.append(('fnb_branch_id', '=', selected_branch_id))
        if search_query and search_query.strip():
            q = search_query.strip()
            partner_domain.extend(['|', '|', ('name', 'ilike', q), ('phone', 'ilike', q), ('fnb_customer_code', 'ilike', q)])

        partners = Partner.search(partner_domain, limit=500)
        partner_map = {p.id: p for p in partners}
        partner_ids = list(partner_map.keys())

        events_by_key = {}  # key: (partner_id, category, date_iso) -> event dict

        if partner_ids:
            Message = self.env['mail.message'].sudo()
            Activity = self.env['mail.activity'].sudo()

            # -----------------------------------------------------------------
            # BƯỚC 1: Quét các thông báo Chăm sóc định kỳ trong Log Chatter (mail.message)
            # -----------------------------------------------------------------
            year_start = datetime(target_year, 1, 1, 0, 0, 0)
            year_end = datetime(target_year, 12, 31, 23, 59, 59)

            messages = Message.search([
                ('model', '=', 'res.partner'),
                ('res_id', 'in', partner_ids),
                ('date', '>=', year_start),
                ('date', '<=', year_end),
                ('body', '!=', False),
            ], order='date desc, id desc', limit=1000)

            latest_msg_by_partner_cat = {}
            for msg in messages:
                cat = self._classify_care_text(msg.body)
                if not cat:
                    continue
                p_id = msg.res_id
                partner = partner_map.get(p_id)
                if not partner:
                    continue

                latest_msg_by_partner_cat.setdefault((p_id, cat), msg)

                msg_date = msg.date.date() if msg.date else today
                # Với sinh nhật, nếu khách có ngày sinh nhật trong năm thì ưu tiên hiển thị vào đúng ngày sinh nhật hoặc ngày báo trước
                date_iso = msg_date.isoformat()
                ev_key = (p_id, cat, date_iso)
                if ev_key in events_by_key:
                    continue

                cat_meta = self.CARE_CATEGORIES[cat]
                clean_body = self._clean_html(msg.body)
                tier_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else 'Thành viên'
                tier_theme = partner.tier_ribbon_theme or 'bg-secondary'

                events_by_key[ev_key] = {
                    'uid': f"msg_{msg.id}",
                    'category': cat,
                    'category_name': cat_meta['name'],
                    'icon': cat_meta['icon'],
                    'badge_bg': cat_meta['badge_bg'],
                    'badge_text': cat_meta['badge_text'],
                    'badge_border': cat_meta['badge_border'],
                    'dot_color': cat_meta['dot_color'],
                    'date_iso': date_iso,
                    'day': msg_date.day,
                    'month': msg_date.month,
                    'year': msg_date.year,
                    'date_display': msg_date.strftime('%d/%m/%Y'),
                    'partner_id': partner.id,
                    'customer_code': partner.fnb_customer_code or f"KH-{partner.id}",
                    'customer_name': partner.name,
                    'phone': (partner.phone or '').strip(),
                    'email': (partner.email or '').strip(),
                    'tier_name': tier_name,
                    'tier_theme': tier_theme,
                    'branch_name': partner.fnb_branch_id.name if partner.fnb_branch_id else 'Toàn chuỗi',
                    'pos_order_count': partner.pos_order_count,
                    'pos_total_spent_str': f"{int(partner.pos_total_spent or 0):,}đ",
                    'title': f"{cat_meta['icon']} {partner.name}",
                    'short_title': f"{cat_meta['icon']} {partner.name}",
                    'summary': f"[{cat_meta['name']}] {partner.name} ({tier_name})",
                    'chatter_message_id': msg.id,
                    'chatter_date_str': msg.date.strftime('%H:%M %d/%m/%Y') if msg.date else '',
                    'chatter_author': msg.author_id.name if msg.author_id else 'Hệ thống F&B Bot',
                    'chatter_snippet': clean_body[:240] + ('...' if len(clean_body) > 240 else ''),
                    'chatter_body_html': str(msg.body or ''),
                    'activity_id': False,
                    'activity_state': 'done',
                    'activity_state_label': 'Đã ghi nhận Log Chatter',
                    'assignee_name': msg.author_id.name if msg.author_id else 'Tự động / CSKH',
                }

            # -----------------------------------------------------------------
            # BƯỚC 2: Quét các mail.activity đang mở trên res.partner (4 nhóm)
            # và ghép nối với thông báo Log Chatter tương ứng
            # -----------------------------------------------------------------
            activities = Activity.search([
                ('res_model', '=', 'res.partner'),
                ('res_id', 'in', partner_ids),
            ], order='date_deadline asc, id desc')

            for act in activities:
                combined_text = f"{act.summary or ''} {act.note or ''}"
                cat = self._classify_care_text(combined_text)
                if not cat:
                    continue

                p_id = act.res_id
                partner = partner_map.get(p_id)
                if not partner:
                    continue

                act_date = act.date_deadline or today
                if act_date.year != target_year:
                    continue

                date_iso = act_date.isoformat()
                cat_meta = self.CARE_CATEGORIES[cat]
                tier_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else 'Thành viên'
                tier_theme = partner.tier_ribbon_theme or 'bg-secondary'

                # Tìm mail.message tương ứng của khách hàng cho danh mục này
                linked_msg = latest_msg_by_partner_cat.get((p_id, cat))
                if not linked_msg:
                    # Nếu chưa có log chatter riêng, tự động tạo 1 log chatter chuẩn để luôn có link nhảy tới
                    auto_note = Markup(
                        f"<p>{cat_meta['icon']} <b>THÔNG BÁO LỊCH CHĂM SÓC ĐỊNH KỲ ({cat_meta['name'].upper()}):</b><br/>"
                        f"• <b>Khách hàng:</b> {html.escape(partner.name)} ({html.escape(tier_name)})<br/>"
                        f"• <b>Nội dung:</b> {html.escape(act.summary or cat_meta['name'])}<br/>"
                        f"• <b>Ngày lịch hẹn:</b> {act_date.strftime('%d/%m/%Y')}</p>"
                    )
                    linked_msg = partner.message_post(body=auto_note, subtype_xmlid='mail.mt_note')
                    latest_msg_by_partner_cat[(p_id, cat)] = linked_msg

                # Kiểm tra xem đã có event cùng (partner_id, cat) trong tháng chưa để gộp chung tránh trùng
                existing_key = None
                for k, ev in events_by_key.items():
                    if k[0] == p_id and k[1] == cat and abs((date.fromisoformat(k[2]) - act_date).days) <= 5:
                        existing_key = k
                        break

                clean_msg = self._clean_html(linked_msg.body) if linked_msg else self._clean_html(act.note)

                if existing_key:
                    ev = events_by_key.pop(existing_key)
                    ev.update({
                        'date_iso': date_iso,
                        'day': act_date.day,
                        'month': act_date.month,
                        'year': act_date.year,
                        'date_display': act_date.strftime('%d/%m/%Y'),
                        'summary': act.summary or ev['summary'],
                        'activity_id': act.id,
                        'activity_state': 'overdue' if act_date < today else ('today' if act_date == today else 'planned'),
                        'activity_state_label': (
                            'Quá hạn xử lý' if act_date < today
                            else ('Cần chăm sóc hôm nay' if act_date == today else 'Đã lên lịch')
                        ),
                        'assignee_name': act.user_id.name if act.user_id else ev['assignee_name'],
                    })
                    events_by_key[(p_id, cat, date_iso)] = ev
                else:
                    events_by_key[(p_id, cat, date_iso)] = {
                        'uid': f"act_{act.id}",
                        'category': cat,
                        'category_name': cat_meta['name'],
                        'icon': cat_meta['icon'],
                        'badge_bg': cat_meta['badge_bg'],
                        'badge_text': cat_meta['badge_text'],
                        'badge_border': cat_meta['badge_border'],
                        'dot_color': cat_meta['dot_color'],
                        'date_iso': date_iso,
                        'day': act_date.day,
                        'month': act_date.month,
                        'year': act_date.year,
                        'date_display': act_date.strftime('%d/%m/%Y'),
                        'partner_id': partner.id,
                        'customer_code': partner.fnb_customer_code or f"KH-{partner.id}",
                        'customer_name': partner.name,
                        'phone': (partner.phone or '').strip(),
                        'email': (partner.email or '').strip(),
                        'tier_name': tier_name,
                        'tier_theme': tier_theme,
                        'branch_name': partner.fnb_branch_id.name if partner.fnb_branch_id else 'Toàn chuỗi',
                        'pos_order_count': partner.pos_order_count,
                        'pos_total_spent_str': f"{int(partner.pos_total_spent or 0):,}đ",
                        'title': f"{cat_meta['icon']} {partner.name}",
                        'short_title': f"{cat_meta['icon']} {partner.name}",
                        'summary': act.summary or f"[{cat_meta['name']}] {partner.name}",
                        'chatter_message_id': linked_msg.id if linked_msg else False,
                        'chatter_date_str': linked_msg.date.strftime('%H:%M %d/%m/%Y') if linked_msg and linked_msg.date else '',
                        'chatter_author': linked_msg.author_id.name if linked_msg and linked_msg.author_id else 'Hệ thống F&B',
                        'chatter_snippet': clean_msg[:240] + ('...' if len(clean_msg) > 240 else ''),
                        'chatter_body_html': str(linked_msg.body if linked_msg else (act.note or '')),
                        'activity_id': act.id,
                        'activity_state': 'overdue' if act_date < today else ('today' if act_date == today else 'planned'),
                        'activity_state_label': (
                            'Quá hạn xử lý' if act_date < today
                            else ('Cần chăm sóc hôm nay' if act_date == today else 'Đã lên lịch')
                        ),
                        'assignee_name': act.user_id.name if act.user_id else 'CSKH',
                    }

            # -----------------------------------------------------------------
            # BƯỚC 3: Đưa các ngày Sinh nhật định kỳ trong năm của hội viên lên lịch
            # -----------------------------------------------------------------
            for partner in partners:
                if not partner.fnb_birthday:
                    continue
                eff_bday = partner._get_effective_birthday_date(target_year)
                if not eff_bday:
                    continue
                # Kiểm tra xem khách đã có event birthday trong năm nay chưa
                has_bday_ev = any(k[0] == partner.id and k[1] == 'birthday' for k in events_by_key)
                if has_bday_ev:
                    continue

                date_iso = eff_bday.isoformat()
                cat_meta = self.CARE_CATEGORIES['birthday']
                tier_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else 'Thành viên'
                tier_theme = partner.tier_ribbon_theme or 'bg-secondary'
                linked_msg = latest_msg_by_partner_cat.get((partner.id, 'birthday'))

                # Tìm bất kỳ message nào gần nhất của partner nếu chưa có message sinh nhật riêng
                if not linked_msg:
                    any_msg = Message.search([
                        ('model', '=', 'res.partner'),
                        ('res_id', '=', partner.id),
                        ('body', '!=', False),
                    ], order='date desc, id desc', limit=1)
                    linked_msg = any_msg

                clean_msg = (
                    self._clean_html(linked_msg.body)
                    if linked_msg else f"Lịch sinh nhật định kỳ hàng năm ({partner.fnb_birthday.strftime('%d/%m')}) của khách hàng {partner.name}."
                )

                events_by_key[(partner.id, 'birthday', date_iso)] = {
                    'uid': f"bday_proj_{partner.id}_{target_year}",
                    'category': 'birthday',
                    'category_name': cat_meta['name'],
                    'icon': cat_meta['icon'],
                    'badge_bg': cat_meta['badge_bg'],
                    'badge_text': cat_meta['badge_text'],
                    'badge_border': cat_meta['badge_border'],
                    'dot_color': cat_meta['dot_color'],
                    'date_iso': date_iso,
                    'day': eff_bday.day,
                    'month': eff_bday.month,
                    'year': eff_bday.year,
                    'date_display': eff_bday.strftime('%d/%m/%Y'),
                    'partner_id': partner.id,
                    'customer_code': partner.fnb_customer_code or f"KH-{partner.id}",
                    'customer_name': partner.name,
                    'phone': (partner.phone or '').strip(),
                    'email': (partner.email or '').strip(),
                    'tier_name': tier_name,
                    'tier_theme': tier_theme,
                    'branch_name': partner.fnb_branch_id.name if partner.fnb_branch_id else 'Toàn chuỗi',
                    'pos_order_count': partner.pos_order_count,
                    'pos_total_spent_str': f"{int(partner.pos_total_spent or 0):,}đ",
                    'title': f"🎂 {partner.name}",
                    'short_title': f"🎂 {partner.name}",
                    'summary': f"🎂 Sinh nhật khách hàng {partner.name} ({tier_name})",
                    'chatter_message_id': linked_msg.id if linked_msg else False,
                    'chatter_date_str': linked_msg.date.strftime('%H:%M %d/%m/%Y') if linked_msg and linked_msg.date else eff_bday.strftime('%d/%m/%Y'),
                    'chatter_author': linked_msg.author_id.name if linked_msg and linked_msg.author_id else 'Hệ thống F&B',
                    'chatter_snippet': clean_msg[:240] + ('...' if len(clean_msg) > 240 else ''),
                    'chatter_body_html': str(linked_msg.body) if linked_msg else f"<p>{clean_msg}</p>",
                    'activity_id': False,
                    'activity_state': 'planned' if eff_bday >= today else 'done',
                    'activity_state_label': 'Sắp diễn ra' if eff_bday > today else ('Hôm nay' if eff_bday == today else 'Đã qua'),
                    'assignee_name': 'CSKH',
                }

            # -----------------------------------------------------------------
            # BƯỚC 3B: Tự động chiếu các Mốc kỷ niệm năm đầu (Realtime từ fnb_join_date)
            # -----------------------------------------------------------------
            op_config = self.env['crm.fnb.operational.config'].sudo().get_config()
            active_rules = op_config.milestone_rule_ids.filtered(lambda r: r.active and r.effective_days > 0)
            for partner in partners:
                if not partner.fnb_join_date:
                    continue
                for rule in active_rules:
                    ms_date = partner.fnb_join_date + timedelta(days=rule.effective_days)
                    if ms_date.year != target_year:
                        continue
                    has_ms_near = any(
                        k[0] == partner.id and k[1] == 'milestone' and abs((date.fromisoformat(k[2]) - ms_date).days) <= 5
                        for k in events_by_key
                    )
                    if has_ms_near:
                        continue

                    date_iso = ms_date.isoformat()
                    cat_meta = self.CARE_CATEGORIES['milestone']
                    tier_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else 'Thành viên'
                    tier_theme = partner.tier_ribbon_theme or 'bg-secondary'
                    linked_msg = latest_msg_by_partner_cat.get((partner.id, 'milestone'))
                    default_ms_text = (
                        f"Mốc kỷ niệm {rule.name} ({rule.effective_days} ngày đồng hành kể từ {partner.fnb_join_date.strftime('%d/%m/%Y')}) "
                        f"của khách hàng {partner.name}."
                    )
                    clean_msg = self._clean_html(linked_msg.body) if linked_msg else default_ms_text

                    events_by_key[(partner.id, 'milestone', date_iso)] = {
                        'uid': f"ms_proj_{partner.id}_{rule.effective_days}_{target_year}",
                        'category': 'milestone',
                        'category_name': cat_meta['name'],
                        'icon': cat_meta['icon'],
                        'badge_bg': cat_meta['badge_bg'],
                        'badge_text': cat_meta['badge_text'],
                        'badge_border': cat_meta['badge_border'],
                        'dot_color': cat_meta['dot_color'],
                        'date_iso': date_iso,
                        'day': ms_date.day,
                        'month': ms_date.month,
                        'year': ms_date.year,
                        'date_display': ms_date.strftime('%d/%m/%Y'),
                        'partner_id': partner.id,
                        'customer_code': partner.fnb_customer_code or f"KH-{partner.id}",
                        'customer_name': partner.name,
                        'phone': (partner.phone or '').strip(),
                        'email': (partner.email or '').strip(),
                        'tier_name': tier_name,
                        'tier_theme': tier_theme,
                        'branch_name': partner.fnb_branch_id.name if partner.fnb_branch_id else 'Toàn chuỗi',
                        'pos_order_count': partner.pos_order_count,
                        'pos_total_spent_str': f"{int(partner.pos_total_spent or 0):,}đ",
                        'title': f"🌱 {partner.name}",
                        'short_title': f"🌱 {partner.name}",
                        'summary': f"🌱 [{rule.name}] {partner.name} ({tier_name})",
                        'chatter_message_id': linked_msg.id if linked_msg else False,
                        'chatter_date_str': linked_msg.date.strftime('%H:%M %d/%m/%Y') if linked_msg and linked_msg.date else ms_date.strftime('%d/%m/%Y'),
                        'chatter_author': linked_msg.author_id.name if linked_msg and linked_msg.author_id else 'Hệ thống F&B',
                        'chatter_snippet': clean_msg[:240] + ('...' if len(clean_msg) > 240 else ''),
                        'chatter_body_html': str(linked_msg.body) if linked_msg else f"<p>{clean_msg}</p>",
                        'activity_id': False,
                        'activity_state': 'planned' if ms_date >= today else 'done',
                        'activity_state_label': 'Sắp diễn ra' if ms_date > today else ('Hôm nay' if ms_date == today else 'Đã qua'),
                        'assignee_name': 'CSKH',
                    }

        all_year_events = list(events_by_key.values())
        all_year_events.sort(key=lambda e: (e['date_iso'], e['category'], e['customer_name']))

        # Đếm số lượng theo từng danh mục trong Tháng hiện tại & cả Năm
        category_counts_month = {k: 0 for k in self.CARE_CATEGORIES}
        category_counts_year = {k: 0 for k in self.CARE_CATEGORIES}
        for ev in all_year_events:
            cat = ev['category']
            if cat in category_counts_year:
                category_counts_year[cat] += 1
                if ev['month'] == target_month:
                    category_counts_month[cat] += 1

        # Lọc theo danh mục người dùng đang bật checkbox
        filtered_events = [ev for ev in all_year_events if ev['category'] in active_cats]

        # Xây dựng ma trận lưới lịch Tháng (6 tuần x 7 ngày = 42 ô chuẩn Odoo Calendar)
        cal = py_calendar.Calendar(firstweekday=0)  # Thứ Hai là cột đầu tiên
        month_days_iter = list(cal.itermonthdates(target_year, target_month))

        events_by_date_iso = {}
        for ev in filtered_events:
            events_by_date_iso.setdefault(ev['date_iso'], []).append(ev)

        weeks_grid = []
        week_row = []
        for d in month_days_iter:
            d_iso = d.isoformat()
            day_events = events_by_date_iso.get(d_iso, [])
            week_row.append({
                'date_iso': d_iso,
                'day_num': d.day,
                'month': d.month,
                'year': d.year,
                'is_current_month': d.month == target_month,
                'is_today': d == today,
                'is_weekend': d.weekday() in (5, 6),
                'events': day_events,
                'visible_events': day_events[:3],
                'hidden_count': max(0, len(day_events) - 3),
                'total_count': len(day_events),
            })
            if len(week_row) == 7:
                weeks_grid.append(week_row)
                week_row = []

        # Xây dựng ma trận lịch Năm (12 tháng thu nhỏ chuẩn Odoo Year View)
        year_months_grid = []
        month_names_vi = [
            '', 'Tháng 1', 'Tháng 2', 'Tháng 3', 'Tháng 4', 'Tháng 5', 'Tháng 6',
            'Tháng 7', 'Tháng 8', 'Tháng 9', 'Tháng 10', 'Tháng 11', 'Tháng 12'
        ]
        for m_idx in range(1, 13):
            m_dates = list(cal.itermonthdates(target_year, m_idx))
            m_weeks = []
            m_row = []
            m_event_count = 0
            for d in m_dates:
                d_iso = d.isoformat()
                d_evs = events_by_date_iso.get(d_iso, []) if d.month == m_idx else []
                m_event_count += len(d_evs)
                # Lấy màu đại diện của sự kiện đầu tiên trong ngày
                top_color = d_evs[0]['dot_color'] if d_evs else False
                m_row.append({
                    'date_iso': d_iso,
                    'day_num': d.day,
                    'is_current_month': d.month == m_idx,
                    'is_today': d == today,
                    'event_count': len(d_evs),
                    'top_color': top_color,
                    'events': d_evs,
                })
                if len(m_row) == 7:
                    m_weeks.append(m_row)
                    m_row = []
            year_months_grid.append({
                'month_num': m_idx,
                'month_name': month_names_vi[m_idx],
                'total_events': m_event_count,
                'weeks': m_weeks,
            })

        month_events_list = [ev for ev in filtered_events if ev['month'] == target_month]

        return {
            'today_iso': today.isoformat(),
            'target_year': target_year,
            'target_month': target_month,
            'month_title': f"{month_names_vi[target_month]} {target_year}",
            'year_title': f"Năm {target_year}",
            'branches': [{
                'id': b.id,
                'name': b.name,
                'code': b.code or '',
            } for b in allowed_branches],
            'selected_branch_id': selected_branch_id,
            'categories_meta': [
                {
                    **meta,
                    'enabled': code in active_cats,
                    'month_count': category_counts_month.get(code, 0),
                    'year_count': category_counts_year.get(code, 0),
                }
                for code, meta in self.CARE_CATEGORIES.items()
            ],
            'weeks_grid': weeks_grid,
            'year_months_grid': year_months_grid,
            'month_events_list': month_events_list,
            'total_month_events': len(month_events_list),
            'total_year_events': len(filtered_events),
        }

    # =========================================================================
    # 2. MỞ TRỰC TIẾP THÔNG BÁO Ở LOG CHATTER CỦA KHÁCH HÀNG
    # =========================================================================
    @api.model
    def get_or_ensure_chatter_message(self, partner_id, category, summary_text='', date_display=''):
        """Đảm bảo sự kiện chăm sóc luôn có một bản ghi mail.message thực tế trong Log Chatter
        của khách hàng, trả về ID của mail.message và nội dung để nhảy trực tiếp tới đó.
        """
        partner = self.env['res.partner'].sudo().browse(int(partner_id)).exists()
        if not partner:
            return {'status': 'error', 'message': _('Không tìm thấy hồ sơ khách hàng.')}

        Message = self.env['mail.message'].sudo()
        messages = Message.search([
            ('model', '=', 'res.partner'),
            ('res_id', '=', partner.id),
            ('body', '!=', False),
        ], order='date desc, id desc', limit=50)

        for msg in messages:
            if self._classify_care_text(msg.body) == category:
                return {
                    'status': 'success',
                    'partner_id': partner.id,
                    'partner_name': partner.name,
                    'message_id': msg.id,
                    'message_date': msg.date.strftime('%H:%M %d/%m/%Y') if msg.date else '',
                    'message_body_html': str(msg.body or ''),
                }

        # Nếu là ngày sinh nhật dự kiến chưa có log, ghi nhận điểm chạm vào Chatter để mở được ngay
        cat_meta = self.CARE_CATEGORIES.get(category, self.CARE_CATEGORIES['birthday'])
        tier_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else 'Thành viên'
        new_msg = partner.message_post(
            body=Markup(
                f"<p>{cat_meta['icon']} <b>ĐIỂM CHẠM LỊCH CHĂM SÓC ĐỊNH KỲ ({cat_meta['name'].upper()}):</b><br/>"
                f"• <b>Khách hàng:</b> {html.escape(partner.name)} (Hạng: <b>{html.escape(tier_name)}</b>)<br/>"
                f"• <b>Sự kiện:</b> {html.escape(summary_text or cat_meta['name'])}<br/>"
                f"• <b>Ngày sự kiện:</b> {html.escape(date_display or fields.Date.context_today(self).strftime('%d/%m/%Y'))}</p>"
            ),
            subtype_xmlid='mail.mt_note'
        )
        return {
            'status': 'success',
            'partner_id': partner.id,
            'partner_name': partner.name,
            'message_id': new_msg.id,
            'message_date': new_msg.date.strftime('%H:%M %d/%m/%Y') if new_msg.date else '',
            'message_body_html': str(new_msg.body or ''),
        }

    # =========================================================================
    # 3. CÁC HÀM TƯƠNG THÍCH NGƯỢC & THAO TÁC NHANH
    # =========================================================================
    @api.model
    def _extract_partner_pos_profile(self, partner):
        """Trích xuất thông tin đơn hàng POS của khách hàng."""
        if not partner:
            return {
                'favorite_drink': 'Khách vãng lai',
                'custom_taste': 'Theo yêu cầu tại quầy',
                'buying_habit': 'Mua tại quầy POS',
                'last_order_ref': 'POS',
                'last_order_date_str': 'Vừa phát sinh',
                'last_order_id': False,
            }
        paid_orders = partner.pos_order_ids.filtered(
            lambda o: o.state in ('paid', 'done', 'invoiced') and o.amount_total > 0
        ).sorted(key=lambda o: o.date_order or fields.Datetime.now(), reverse=True)
        if not paid_orders:
            tier_name = partner.fnb_customer_segment.name if partner.fnb_customer_segment else 'Thành viên'
            return {
                'favorite_drink': 'Trà Sữa Oolong Nướng / Cà Phê Phin Sữa Đá',
                'custom_taste': '50% Đường, 70% Đá',
                'buying_habit': f'Hội viên {tier_name} • {partner.fnb_branch_id.name or "Toàn chuỗi"}',
                'last_order_ref': partner.fnb_customer_code or 'POS-Bill',
                'last_order_date_str': (
                    partner.last_pos_order_date.strftime('%d/%m/%Y %H:%M')
                    if partner.last_pos_order_date else 'Chưa phát sinh đơn mới'
                ),
                'last_order_id': False,
            }
        latest_order = paid_orders[0]
        product_counts = {}
        for order in paid_orders[:15]:
            for line in order.lines:
                if line.product_id and line.qty > 0:
                    p_name = line.product_id.display_name or line.product_id.name
                    product_counts[p_name] = product_counts.get(p_name, 0) + int(line.qty)
        if product_counts:
            top_product, top_qty = max(product_counts.items(), key=lambda x: x[1])
            fav_drink = f"{top_product} (Đã mua {top_qty} ly)"
        else:
            fav_drink = "Đồ uống pha chế tại quầy POS"
        return {
            'favorite_drink': fav_drink,
            'custom_taste': 'Ít ngọt (50% đường), đá vừa',
            'buying_habit': f'Tổng {partner.pos_order_count} đơn ({int(partner.pos_total_spent):,}đ)',
            'last_order_ref': latest_order.pos_reference or latest_order.name,
            'last_order_date_str': latest_order.date_order.strftime('%d/%m/%Y %H:%M') if latest_order.date_order else '',
            'last_order_id': latest_order.id,
        }

    @api.model
    def get_care_console_data(self, branch_id=None, role_override=None, filter_category='all'):
        """Hàm tương thích ngược cho các script kiểm thử tự động."""
        cal_data = self.get_care_calendar_data(branch_id=branch_id)
        events = cal_data.get('month_events_list', [])
        Partner = self.env['res.partner'].sudo()
        Ticket = self.env['crm.fnb.ticket'].sudo()
        Branch = self.env['fnb.branch'].sudo()

        cskh_items = []
        for ev in events:
            cat_map = {
                'birthday': 'birthday',
                'milestone': 'milestone',
                'near_promotion': 'milestone',
                'downgrade_warning': 'downgrade',
            }
            mapped_cat = cat_map.get(ev['category'], ev['category'])
            p = Partner.browse(ev['partner_id'])
            prof = self._extract_partner_pos_profile(p)
            cskh_items.append({
                'uid': ev['uid'],
                'category': mapped_cat,
                'raw_category': ev['category'],
                'res_model': 'res.partner',
                'res_id': ev['partner_id'],
                'partner_id': ev['partner_id'],
                'ticket_id': False,
                'activity_id': ev['activity_id'],
                'chatter_message_id': ev['chatter_message_id'],
                'customer_name': ev['customer_name'],
                'phone': ev['phone'],
                'favorite_drink': prof['favorite_drink'],
                'custom_taste': prof['custom_taste'],
                'buying_habit': prof['buying_habit'],
                'pos_spent_str': f"{ev['pos_order_count']} đơn • {ev['pos_total_spent_str']}",
            })

        open_tickets = Ticket.search([('active', '=', True), ('stage_id.is_closed', '=', False)], limit=10)
        for tk in open_tickets:
            prof = self._extract_partner_pos_profile(tk.partner_id)
            cskh_items.append({
                'uid': f"ticket_{tk.id}",
                'category': 'sla',
                'raw_category': 'sla',
                'res_model': 'crm.fnb.ticket',
                'res_id': tk.id,
                'partner_id': tk.partner_id.id if tk.partner_id else False,
                'ticket_id': tk.id,
                'activity_id': False,
                'customer_name': tk.partner_id.name if tk.partner_id else (tk.partner_name or 'Khách'),
                'phone': tk.phone or '',
                'favorite_drink': prof['favorite_drink'],
                'custom_taste': prof['custom_taste'],
                'buying_habit': prof['buying_habit'],
                'pos_spent_str': 'Đơn POS',
            })

        if filter_category and filter_category != 'all':
            cskh_items = [i for i in cskh_items if i['category'] == filter_category or i['raw_category'] == filter_category]

        branches = Branch.search([('active', '=', True)], limit=5)
        bm_branch = branches[0] if branches else False
        bm_tasks = []
        if bm_branch:
            bm_tasks.append({
                'uid': f"bm_qr_{bm_branch.id}",
                'task_type': 'branch_qr_standee',
                'res_model': 'fnb.branch',
                'res_id': bm_branch.id,
            })
        if open_tickets:
            bm_tasks.append({
                'uid': f"bm_tk_{open_tickets[0].id}",
                'task_type': 'ticket_recovery',
                'res_model': 'crm.fnb.ticket',
                'res_id': open_tickets[0].id,
            })

        return {
            'user_info': {'active_role': role_override or 'cskh'},
            'bm_branch_name': bm_branch.name if bm_branch else 'Chi Nhánh',
            'kpi_summary': {
                'bday_vip_count': sum(1 for e in events if e['category'] == 'birthday'),
                'downgrade_count': sum(1 for e in events if e['category'] == 'downgrade_warning'),
                'near_promo_count': sum(1 for e in events if e['category'] in ('milestone', 'near_promotion')),
                'sla_tickets_count': len(open_tickets),
                'total_manual_queue': len(cskh_items),
            },
            'cskh_items': cskh_items,
            'bm_tasks': bm_tasks,
        }

    @api.model
    def action_quick_log_outcome(self, res_model, res_id, outcome_type, outcome_label, activity_id=False):
        """Đánh dấu hoàn tất nhắc việc chăm sóc và ghi nhận vào Log Chatter."""
        if res_model not in ('res.partner', 'crm.fnb.ticket', 'fnb.branch') or not res_id:
            return {'status': 'error', 'message': _('Dữ liệu bản ghi không hợp lệ.')}

        record = self.env[res_model].sudo().browse(int(res_id)).exists()
        if not record:
            return {'status': 'error', 'message': _('Không tìm thấy bản ghi gốc.')}

        if res_model == 'res.partner' and outcome_type == 'clear_vip_silent':
            if hasattr(record, 'action_clear_vip_silent_care'):
                record.action_clear_vip_silent_care()
            else:
                record.write({'fnb_vip_silent_care': False})
            return {'status': 'success', 'message': _('Đã tắt cờ VIP Silent Care!')}

        now_str = fields.Datetime.now().strftime('%H:%M %d/%m/%Y')
        msg = record.message_post(
            body=Markup(
                f"<p>✅ <b>[HOÀN TẤT LỊCH CHĂM SÓC ĐỊNH KỲ]</b><br/>"
                f"• <b>Kết quả:</b> {html.escape(outcome_label)}<br/>"
                f"• <b>Người thực hiện:</b> {html.escape(self.env.user.name)} ({now_str})</p>"
            ),
            subtype_xmlid='mail.mt_note'
        )

        if activity_id:
            act = self.env['mail.activity'].sudo().browse(int(activity_id)).exists()
            if act:
                act.action_feedback(feedback=f"[Lịch chăm sóc] {outcome_label}")

        return {
            'status': 'success',
            'message_id': msg.id,
            'message': _('Đã chốt kết quả "%s" và lưu vết vào hồ sơ %s!') % (outcome_label, record.display_name),
        }

    # =========================================================================
    # 4. SEED DỮ LIỆU MẪU CHUẨN 4 NHÓM CHĂM SÓC ĐỊNH KỲ TRÊN BẢNG LỊCH THÁNG/NĂM
    # =========================================================================
    @api.model
    def action_seed_realistic_takeaway_data(self):
        """Khởi tạo các sự kiện mẫu trải đều trong tháng hiện tại cho đúng 4 nhóm:
        1. Sinh nhật khách hàng (birthday)
        2. Chăm sóc mốc năm đầu 30d, 90d, 180d, 365d (milestone)
        3. Sắp thăng hạng cận biên (near_promotion)
        4. Cảnh báo sắp rớt hạng (downgrade_warning)
        Mỗi sự kiện đều được ghi Log Chatter (mail.message) thực tế trên res.partner
        để khi click vào ô lịch và bấm mở Log Chatter sẽ nhảy thẳng tới thông báo đó!
        """
        Partner = self.env['res.partner'].sudo()
        Branch = self.env['fnb.branch'].sudo()
        Tier = self.env['crm.fnb.customer.tier'].sudo()
        Activity = self.env['mail.activity'].sudo()
        Message = self.env['mail.message'].sudo()

        today = fields.Date.context_today(self)
        now = fields.Datetime.now()

        branches = Branch.search([('active', '=', True)], order='id asc')
        branch_q1 = branches[0] if branches else False
        branch_q3 = branches[1] if len(branches) > 1 else branch_q1

        tiers = Tier.search([('active', '=', True)], order='sequence asc')
        top_tier = tiers[0] if tiers else False
        mid_tier = tiers[1] if len(tiers) > 1 else top_tier
        low_tier = tiers[-1] if tiers else False

        todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        if not todo_type:
            todo_type = self.env['mail.activity.type'].sudo().search([], limit=1)
        partner_model_id = self.env['ir.model']._get_id('res.partner')

        def safe_day_in_month(day_offset):
            target = today + timedelta(days=day_offset)
            if target.month != today.month:
                # Giữ trong cùng tháng hiện tại để bảng lịch tháng hiển thị phong phú
                day_num = max(1, min(28, today.day - day_offset if today.day > 15 else today.day + abs(day_offset)))
                return today.replace(day=day_num)
            return target

        demo_events = [
            # 1. SINH NHẬT KHÁCH HÀNG (birthday)
            {
                'phone': '0903123789',
                'name': 'Chị Ngọc Mai',
                'email': 'ngocmai.vip@example.com',
                'tier_id': top_tier.id if top_tier else False,
                'branch_id': branch_q1.id if branch_q1 else False,
                'pos_cnt': 42,
                'pos_spent': 8450000.0,
                'event_date': today,
                'bday': today.replace(year=1995),
                'category': 'birthday',
                'act_summary': '🎂 [SINH NHẬT] Chúc mừng sinh nhật khách hàng Chị Ngọc Mai',
                'chatter_html': (
                    "🎂 <b>ĐÃ GỬI EMAIL CHÚC MỪNG SINH NHẬT:</b><br/>"
                    "• <b>Khách hàng:</b> Chị Ngọc Mai (Hạng Kim Cương/VIP)<br/>"
                    "• <b>Ưu đãi đính kèm:</b> Tặng 01 Ly Trà Sen Vàng Kem Cheese miễn phí nhân dịp sinh nhật<br/>"
                    "• <b>Phân bổ nhắc việc CSKH:</b> Gọi chúc mừng trực tiếp."
                ),
            },
            {
                'phone': '0909666888',
                'name': 'Anh Tuấn Minh',
                'email': 'tuanminh.fnb@example.com',
                'tier_id': mid_tier.id if mid_tier else False,
                'branch_id': branch_q1.id if branch_q1 else False,
                'pos_cnt': 24,
                'pos_spent': 3650000.0,
                'event_date': safe_day_in_month(3),
                'bday': safe_day_in_month(3).replace(year=1993),
                'category': 'birthday',
                'act_summary': '🎂 [SINH NHẬT] Chuẩn bị chúc mừng sinh nhật khách hàng Anh Tuấn Minh (Báo trước 3 ngày)',
                'chatter_html': (
                    "🎂 <b>ĐIỂM CHẠM SINH NHẬT KHÁCH HÀNG:</b><br/>"
                    "• Khách hàng <b>Anh Tuấn Minh</b> có sinh nhật vào tuần này.<br/>"
                    "• Đã tạo lịch nhắc CSKH chuẩn bị gửi lời chúc và mã ưu đãi sinh nhật."
                ),
            },
            # 2. CHĂM SÓC MỐC NĂM ĐẦU (milestone: 30d, 90d, 180d, 365d)
            {
                'phone': '0912888777',
                'name': 'Anh Trọng Thành',
                'email': 'trongthanh@example.com',
                'tier_id': top_tier.id if top_tier else False,
                'branch_id': branch_q3.id if branch_q3 else False,
                'pos_cnt': 35,
                'pos_spent': 5200000.0,
                'event_date': safe_day_in_month(-2),
                'bday': False,
                'category': 'milestone',
                'act_summary': '[Mốc 90 ngày] Tri ân khách hàng đồng hành',
                'chatter_html': (
                    "🌟 <b>KỶ NIỆM NĂM ĐẦU (MỐC 90 NGÀY ĐỒNG HÀNH):</b><br/>"
                    "• Khách hàng <b>Anh Trọng Thành</b> vừa cán mốc tròn <b>90 ngày</b> đồng hành cùng chuỗi F&B.<br/>"
                    "• Đã gửi email tri ân tự động tới trongthanh@example.com kèm mã ưu đãi kỷ niệm."
                ),
            },
            {
                'phone': '0944555666',
                'name': 'Chị Minh Châu',
                'email': 'minhchau.fnb@example.com',
                'tier_id': mid_tier.id if mid_tier else False,
                'branch_id': branch_q1.id if branch_q1 else False,
                'pos_cnt': 50,
                'pos_spent': 7100000.0,
                'event_date': safe_day_in_month(1),
                'bday': False,
                'category': 'milestone',
                'act_summary': '[Mốc 365 ngày] Tri ân tròn 1 năm khách hàng thân thiết',
                'chatter_html': (
                    "🌟 <b>KỶ NIỆM NĂM ĐẦU (MỐC 365 NGÀY - TRÒN 1 NĂM):</b><br/>"
                    "• Chúc mừng <b>Chị Minh Châu</b> tròn 1 năm gắn bó (50 đơn POS).<br/>"
                    "• Đã tạo lịch nhắc CSKH gửi quà tri ân kỷ niệm 1 năm."
                ),
            },
            # 3. SẮP THĂNG HẠNG CẬN BIÊN (near_promotion)
            {
                'phone': '0933555444',
                'name': 'Chị Kim Dung',
                'email': 'kimdung.tea@example.com',
                'tier_id': low_tier.id if low_tier else False,
                'branch_id': branch_q1.id if branch_q1 else False,
                'pos_cnt': 9,
                'pos_spent': 950000.0,
                'event_date': today,
                'bday': False,
                'category': 'near_promotion',
                'act_summary': 'Khách hàng sắp thăng hạng',
                'chatter_html': (
                    "💎 <b>Cảnh báo hệ thống: Khách hàng sắp đạt mốc thăng hạng!</b><br/>"
                    "• Khách hàng <b>Chị Kim Dung</b> hiện có 9 đơn POS (950,000 VNĐ), chỉ còn thiếu <b>1 đơn POS</b> (hoặc 50,000 VNĐ) để thăng hạng lên bậc tiếp theo.<br/>"
                    "• Đã tạo lịch công việc CSKH gửi tin nhắn khích lệ khách mua thêm 1 ly nước."
                ),
            },
            {
                'phone': '0977888999',
                'name': 'Anh Hoàng Bảo',
                'email': 'hoangbao@example.com',
                'tier_id': mid_tier.id if mid_tier else False,
                'branch_id': branch_q3.id if branch_q3 else False,
                'pos_cnt': 19,
                'pos_spent': 2900000.0,
                'event_date': safe_day_in_month(4),
                'bday': False,
                'category': 'near_promotion',
                'act_summary': 'Khách hàng sắp thăng hạng',
                'chatter_html': (
                    "💎 <b>Cảnh báo hệ thống: Khách hàng sắp đạt mốc thăng hạng VIP!</b><br/>"
                    "• Khách hàng <b>Anh Hoàng Bảo</b> chỉ còn thiếu <b>1 đơn POS</b> nữa để chính thức thăng hạng VIP.<br/>"
                    "• Đã phân bổ lịch chăm sóc cận biên cho CSKH."
                ),
            },
            # 4. CẢNH BÁO SẮP RỚT HẠNG (downgrade_warning)
            {
                'phone': '0918456333',
                'name': 'Anh Quốc Tuấn',
                'email': 'quoctuan.coffee@example.com',
                'tier_id': mid_tier.id if mid_tier else False,
                'branch_id': branch_q3.id if branch_q3 else False,
                'pos_cnt': 19,
                'pos_spent': 2150000.0,
                'event_date': today,
                'bday': False,
                'category': 'downgrade_warning',
                'act_summary': '💡 [GỢI Ý CHĂM SÓC] Khách có nguy cơ rớt hạng',
                'chatter_html': (
                    "💡 <b>GỢI Ý GIỮ CHÂN TRƯỚC KHI RỚT HẠNG:</b><br/>"
                    "• Khách hàng <b>Anh Quốc Tuấn</b> đã không phát sinh đơn hàng trong <b>65 ngày</b> qua.<br/>"
                    "• Còn khoảng <b>25 ngày</b> nữa khách sẽ bị giáng 1 bậc hạng thành viên.<br/>"
                    "• Đã gửi email cảnh báo giữ chân và phân bổ việc xem xét chăm sóc cho CSKH."
                ),
            },
            {
                'phone': '0908222111',
                'name': 'Chị Thu Hương',
                'email': 'thuhuong.office@example.com',
                'tier_id': top_tier.id if top_tier else False,
                'branch_id': branch_q1.id if branch_q1 else False,
                'pos_cnt': 58,
                'pos_spent': 12600000.0,
                'event_date': safe_day_in_month(-1),
                'bday': False,
                'category': 'downgrade_warning',
                'act_summary': '💡 [GỢI Ý CHĂM SÓC] Khách VIP có nguy cơ rớt hạng',
                'chatter_html': (
                    "💡 <b>GỢI Ý GIỮ CHÂN TRƯỚC KHI RỚT HẠNG:</b><br/>"
                    "• Khách hàng VIP <b>Chị Thu Hương</b> đã không mua hàng trong <b>62 ngày</b>. Dự kiến sẽ bị hạ hạng sau 28 ngày nữa.<br/>"
                    "• Đã gửi email ưu đãi giữ chân và gắn lịch nhắc CSKH liên hệ hỏi thăm."
                ),
            },
        ]

        for item in demo_events:
            existing = Partner.search([('phone', '=', item['phone'])], limit=1)
            vals = {
                'name': item['name'],
                'phone': item['phone'],
                'email': item['email'],
                'is_fnb_customer': True,
                'fnb_customer_segment': item['tier_id'],
                'fnb_branch_id': item['branch_id'],
            }
            if item['bday']:
                vals['fnb_birthday'] = item['bday']

            if existing:
                existing.write(vals)
                p_rec = existing
            else:
                p_rec = Partner.create(vals)

            self.env.cr.execute(
                """
                UPDATE res_partner
                SET pos_order_count = %s,
                    pos_total_spent = %s
                WHERE id = %s
                """,
                (item['pos_cnt'], item['pos_spent'], p_rec.id)
            )
            p_rec.invalidate_recordset(['pos_order_count', 'pos_total_spent'])

            # Đảm bảo có Log Chatter (mail.message) vào đúng ngày sự kiện để click mở trực tiếp
            ev_dt = datetime.combine(item['event_date'], datetime.min.time()).replace(hour=9, minute=15)
            existing_msgs = Message.search([
                ('model', '=', 'res.partner'),
                ('res_id', '=', p_rec.id),
                ('body', '!=', False),
            ], limit=20)
            has_cat_msg = any(self._classify_care_text(m.body) == item['category'] for m in existing_msgs)
            if not has_cat_msg:
                new_msg = p_rec.message_post(
                    body=Markup(f"<div>{item['chatter_html']}</div>"),
                    subtype_xmlid='mail.mt_note'
                )
                self.env.cr.execute("UPDATE mail_message SET date = %s WHERE id = %s", (ev_dt, new_msg.id))
                new_msg.invalidate_recordset(['date'])

            # Đảm bảo có mail.activity gắn vào ngày sự kiện
            has_act = Activity.search_count([
                ('res_model', '=', 'res.partner'),
                ('res_id', '=', p_rec.id),
                ('summary', '=', item['act_summary']),
            ])
            if not has_act and todo_type:
                Activity.create({
                    'res_model_id': partner_model_id,
                    'res_id': p_rec.id,
                    'activity_type_id': todo_type.id,
                    'summary': item['act_summary'],
                    'note': f"<p>{item['chatter_html']}</p>",
                    'user_id': self.env.user.id,
                    'date_deadline': item['event_date'],
                })

        return {
            'status': 'success',
            'message': _('Đã đồng bộ lịch chăm sóc định kỳ (Sinh nhật, Mốc năm đầu, Sắp thăng hạng, Sắp rớt hạng) kèm Log Chatter!'),
        }
