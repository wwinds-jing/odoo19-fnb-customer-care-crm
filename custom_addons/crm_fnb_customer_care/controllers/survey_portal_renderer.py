# -*- coding: utf-8 -*-
import html
import json
import os
from datetime import timedelta

from odoo import fields  # type: ignore[reportMissingImports]

_ASSET_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', 'static', 'src', 'survey_portal'))


def _read_portal_asset(filename):
    path = os.path.join(_ASSET_DIR, filename)
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return f.read()
    except OSError:
        return ''


# =============================================================================
# STATIC CONFIG FOR CONCEPT E3 INTERACTIVE FORM (ZERO-EMOJI)
# =============================================================================
E3_CLIENT_CONFIG = {
    'tagsByTier': {
        'default': [
            'Món ăn hợp khẩu vị',
            'Phục vụ chu đáo',
            'Không gian sạch sẽ',
            'Đợi món hơi lâu',
        ],
        'low': [
            'Đợi món quá lâu',
            'Món nguội / chưa vừa miệng',
            'Nhầm hoặc thiếu món',
            'Thái độ phục vụ chưa tốt',
            'Bàn ăn / không gian chưa sạch',
            'Giá chưa tương xứng',
        ],
        'mid': [
            'Hương vị cần đậm đà hơn',
            'Cần lên món nhanh hơn giờ cao điểm',
            'Không gian hơi ồn',
            'Thực đơn cần đa dạng hơn',
            'Chỗ ngồi chưa thật thoải mái',
        ],
        'high': [
            'Món ăn ngon, tròn vị',
            'Lên món nhanh, đúng đơn',
            'Nhân viên thân thiện, chu đáo',
            'Không gian sạch đẹp, ấm cúng',
            'Sẽ quay lại ủng hộ',
        ],
    },
    'csatCaptions': {
        '0': 'Chạm để đánh giá trải nghiệm hôm nay',
        '1': 'Nhà hàng rất tiếc vì trải nghiệm chưa trọn vẹn',
        '2': 'Cảm ơn Quý khách đã thẳng thắn góp ý để quán cải thiện',
        '3': 'Cảm ơn Quý khách, quán sẽ hoàn thiện hơn nữa',
        '4': 'Rất vui khi bữa ăn hôm nay làm Quý khách hài lòng',
        '5': 'Tuyệt vời — Cảm ơn Quý khách đã yêu thích trải nghiệm hôm nay',
    },
    'stubHigh': {
        'eyebrow': 'CUỐNG VÉ PHẢN HỒI',
        'desc': 'Cảm ơn Quý khách đã dành thời gian chia sẻ cùng nhà hàng',
    },
    'stubLow': {
        'eyebrow': 'ƯU TIÊN PHẢN HỒI',
        'desc': 'Quản lý chi nhánh sẽ liên hệ lắng nghe trực tiếp',
    },
}


# =============================================================================
# INLINE SVG ICONS (ZERO-EMOJI, ZERO-CDN)
# =============================================================================
def _svg_mark(s=18):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<path d="M5 6.5h4.2a2.4 2.4 0 0 1 0 4.8H5V6.5z"/>'
        f'<path d="M5 11.3h4.8a2.6 2.6 0 0 1 0 5.2H5v-5.2z"/>'
        f'<path d="M14.2 7l2.9 9.5L20 7"/></svg>'
    )


def _svg_star(s=17):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<path d="M12 2.9l2.75 5.58 6.16.9-4.46 4.35 1.05 6.14L12 16.97l-5.5 2.9 1.05-6.14L3.09 9.38l6.16-.9L12 2.9z"/></svg>'
    )


def _svg_chevron(s=12):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<path d="m6 9 6 6 6-6"/></svg>'
    )


def _svg_check(s=12):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<path d="M20 6 9 17l-5-5"/></svg>'
    )


def _svg_plus(s=11):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<path d="M12 5v14"/><path d="M5 12h14"/></svg>'
    )


def _svg_alert(s=13):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<circle cx="12" cy="12" r="9"/><path d="M12 8v4"/><path d="M12 16h.01"/></svg>'
    )


def _svg_scissors(s=14):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/>'
        f'<path d="M20 4 8.2 15.8"/><path d="M14.5 14.5 20 20"/><path d="M8.2 8.2 12 12"/></svg>'
    )


def _svg_receipt(s=13):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<path d="M5 3h14v18l-2.3-1.5-2.3 1.5-2.4-1.5-2.4 1.5-2.3-1.5L5 21V3z"/>'
        f'<path d="M9 8h6"/><path d="M9 12h6"/></svg>'
    )


def _svg_clock(s=13):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.2 2"/></svg>'
    )


def _svg_qr_expired(s=13):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/>'
        f'<rect x="4" y="14" width="6" height="6" rx="1"/><path d="M14 14h2v2h-2z"/>'
        f'<path d="M18 14h2v4h-4v-2"/><path d="M14 19h6"/></svg>'
    )


def _svg_compass(s=13):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<circle cx="12" cy="12" r="9"/><path d="m14.8 9.2-1.8 4.8-4.8 1.8 1.8-4.8 4.8-1.8z"/></svg>'
    )


def _svg_shield_check(s=13):
    return (
        f'<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        f'<path d="M12 3l7 3v5c0 4.5-3 8.3-7 9.8-4-1.5-7-5.3-7-9.8V6l7-3z"/>'
        f'<path d="m9.2 12.2 2 2 3.8-4"/></svg>'
    )


# =============================================================================
# FORMAT & CONTEXT HELPERS (NO INTERNAL CODES EXPOSED - L19)
# =============================================================================
def _esc(val):
    return html.escape(str(val if val is not None and val is not False else ''))


def _format_vnd(amount):
    try:
        val = int(round(float(amount or 0)))
        return f"{val:,}".replace(',', '.') + 'đ'
    except (TypeError, ValueError):
        return ''


def _to_local_dt(env, dt=None):
    target_dt = dt or fields.Datetime.now()
    if env is not None:
        try:
            ctx_env = env(context=dict(env.context, tz=env.context.get('tz') or 'Asia/Ho_Chi_Minh'))
            return fields.Datetime.context_timestamp(ctx_env['res.users'].sudo(), target_dt)
        except Exception:
            pass
    return target_dt + timedelta(hours=7)


def _format_dt_full(env, dt=None):
    local_dt = _to_local_dt(env, dt)
    return local_dt.strftime('%d/%m/%Y · %H:%M')


def _format_dt_time(env, dt=None):
    local_dt = _to_local_dt(env, dt)
    return local_dt.strftime('%H:%M')


def _resolve_brand_and_branch(env=None, branch=None, survey=None, pos_order=None):
    b = branch
    if not b and survey and getattr(survey, 'branch_id', False):
        b = survey.branch_id
    if not b and pos_order and getattr(pos_order, 'fnb_branch_id', False):
        b = pos_order.fnb_branch_id

    company = None
    if b and getattr(b, 'company_id', False):
        company = b.company_id
    elif pos_order and getattr(pos_order, 'company_id', False):
        company = pos_order.company_id
    elif env is not None:
        try:
            company = env.company
        except Exception:
            company = None

    brand_name = (company.name if company else '') or 'Hệ thống Nhà hàng F&B'
    branch_name = (b.name if b else '') or 'Chuỗi Nhà hàng F&B'
    return brand_name, branch_name, b


def _render_pass_header(brand_name, branch_name, pass_code):
    return f"""
      <header class="e3-pass-band">
        <div class="e3-band-left">
          <span class="e3-pass-monogram" data-slot="brand_logo">{_svg_mark(18)}</span>
          <div class="e3-band-text">
            <div class="e3-band-name" data-slot="brand_name">{_esc(brand_name)}</div>
            <div class="e3-band-sub" data-slot="branch_name">{_esc(branch_name)}</div>
          </div>
        </div>
        <span class="e3-pass-code-pill" data-slot="pass_code">{_esc(pass_code)}</span>
      </header>
    """


def _render_seal_box(title, meta, icon_svg=None):
    icon = icon_svg or _svg_shield_check(13)
    return f"""
      <div class="e3-seal-box">
        <div class="e3-seal-top">
          <span class="e3-seal-icon">{icon}</span>
          <span>{_esc(title)}</span>
        </div>
        <div class="e3-seal-meta">{_esc(meta)}</div>
      </div>
    """


def render_full_page(title, card_html, include_js=False, config_data=None):
    tokens_css = _read_portal_asset('tokens.css')
    portal_css = _read_portal_asset('survey_portal.css')

    config_script = ''
    js_tag = ''
    if include_js:
        payload = json.dumps(config_data or E3_CLIENT_CONFIG, ensure_ascii=False)
        # Prevent accidental closing script tag injection
        payload = payload.replace('</', '<\\/')
        portal_js = _read_portal_asset('survey_portal.js').replace('</script>', '<\\/script>')
        config_script = f'<script id="e3ConfigData" type="application/json">{payload}</script>'
        js_tag = f'<script>{portal_js}</script>'

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="utf-8"/>
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover"/>
  <title>{_esc(title)}</title>
  <style>
{tokens_css}
{portal_css}
  </style>
</head>
<body>
  <main class="o_fnb_survey_page" id="fnbSurveyRoot">
    <div class="e3-stage" id="e3Stage">
      {card_html}
    </div>
    <div class="e3-toast" id="e3Toast" role="status" aria-live="polite"></div>
  </main>
  {config_script}
  {js_tag}
</body>
</html>"""


# =============================================================================
# 1. FORM STATE (BILL POS / QR BÀN / EMAIL SURVEY)
# =============================================================================
def render_form_page(survey=None, branch=None, table_no='', submit_url='', error_msg=''):
    if survey:
        ticket = survey.ticket_id
        env = survey.env
        pos_order = survey.pos_order_id
        tpl = survey.template_id or env['crm.fnb.survey.template'].sudo().get_contextual_template(
            'survey', ticket=ticket, source=survey.source
        )
        action_url = submit_url or f"/fnb/survey/{_esc(survey.token)}/submit"
        cust_name_val = survey.partner_name or ''
        cust_phone_val = survey.phone or ''
        cust_email_val = survey.email or ''
        effective_table = table_no or (getattr(survey, 'table_no', '') or '')
    else:
        ticket = None
        env = branch.env if branch else None
        pos_order = None
        tpl = env['crm.fnb.survey.template'].sudo().get_contextual_template(
            'survey', source='qr_static' if branch else None
        ) if env else None
        action_url = submit_url or '#'
        cust_name_val = ''
        cust_phone_val = ''
        cust_email_val = ''
        effective_table = table_no or ''

    brand_name, branch_name, resolved_branch = _resolve_brand_and_branch(
        env=env, branch=branch, survey=survey, pos_order=pos_order
    )

    is_pos = bool(pos_order)
    if is_pos:
        pass_code = pos_order.pos_reference or pos_order.name or 'HÓA ĐƠN POS'
    elif effective_table:
        pass_code = f"BÀN {effective_table.strip().upper()}"
    elif branch or (survey and survey.source == 'qr_static'):
        pass_code = 'QR TẠI BÀN'
    else:
        pass_code = 'PHIẾU PHẢN HỒI'

    guest_display = cust_name_val.strip() or 'Quý khách'
    pos_table = getattr(pos_order, 'table_id', False) if pos_order else False
    if effective_table:
        location_display = f"Bàn {effective_table.strip()}"
    elif pos_table:
        location_display = pos_table.display_name or 'Tại quán'
    elif is_pos:
        location_display = 'Tại quầy'
    else:
        location_display = branch_name

    if is_pos:
        col3_label = 'Thu ngân'
        col3_value = (pos_order.user_id.name if pos_order.user_id else '') or 'Nhân viên phục vụ'
    else:
        col3_label = 'Thời gian'
        col3_value = _format_dt_time(env)

    # Bill POS Expander (Only rendered for POS orders with lines)
    bill_html = ''
    if is_pos and pos_order.lines:
        line_rows = []
        for line in pos_order.lines:
            p_name = (line.product_id.display_name or line.product_id.name or 'Món') if line.product_id else 'Món'
            qty_val = line.qty or 0
            qty_str = int(qty_val) if float(qty_val).is_integer() else qty_val
            line_amt = getattr(line, 'price_subtotal_incl', False)
            if line_amt is False:
                line_amt = getattr(line, 'price_subtotal', 0)
            price_str = _format_vnd(line_amt) if line_amt else ''
            line_rows.append(
                f'<div class="e3-bill-line">'
                f'<span class="e3-bill-line-name">{_esc(p_name)} (x{_esc(qty_str)})</span>'
                f'<span class="e3-bill-line-price">{_esc(price_str)}</span>'
                f'</div>'
            )
        bill_total_str = _format_vnd(pos_order.amount_total)
        bill_html = f"""
          <div class="e3-bill-strip">
            <span>Chi tiết hóa đơn · <strong data-slot="bill_total">{_esc(bill_total_str)}</strong></span>
            <button type="button" class="e3-bill-btn" id="e3BillToggle" aria-expanded="false">
              <span>{len(pos_order.lines)} món</span>
              {_svg_chevron(12)}
            </button>
          </div>
          <div class="e3-bill-collapse" id="e3BillCollapse">
            <div class="e3-bill-collapse-inner">
              <div class="e3-bill-items" data-slot="bill_lines">{''.join(line_rows)}</div>
            </div>
          </div>
        """

    csat_q = (
        tpl.csat_question if tpl and tpl.csat_question
        else 'Quý khách đánh giá thế nào về hương vị món ăn, không gian và phục vụ hôm nay?'
    )
    nps_q = (
        tpl.nps_question if tpl and tpl.nps_question
        else 'Trên thang điểm 0 – 10, Quý khách có sẵn lòng giới thiệu nhà hàng cho bạn bè hoặc người thân không?'
    )
    fb_placeholder = (
        tpl.feedback_placeholder if tpl and tpl.feedback_placeholder
        else 'Nhắn thêm cho bếp hoặc quản lý chi nhánh...'
    )

    server_alert_html = ''
    if error_msg:
        server_alert_html = (
            f'<div class="e3-server-alert" id="e3ServerAlert" role="alert">'
            f'{_svg_alert(14)}<span>{_esc(error_msg)}</span></div>'
        )
    else:
        server_alert_html = (
            '<div class="e3-server-alert" id="e3ServerAlert" role="alert" style="display:none;">'
            f'{_svg_alert(14)}<span></span></div>'
        )

    seg_btns = ''.join(
        f'<button type="button" class="e3-seg-btn" data-e3-star="{n}" aria-label="{n} sao" aria-pressed="false">'
        f'{_svg_star(17)}<span>{n}</span></button>'
        for n in range(1, 6)
    )

    tick_btns = ''.join(
        f'<button type="button" class="e3-tick-btn" data-e3-nps="{k}" aria-pressed="false">{k}</button>'
        for k in range(11)
    )

    stub_default = E3_CLIENT_CONFIG['stubHigh']

    card_html = f"""
      <form id="fnbSurveyForm" method="POST" action="{_esc(action_url)}" novalidate>
        <input type="hidden" name="table_no" value="{_esc(effective_table)}"/>
        <input type="hidden" id="e3CsatInput" name="csat_score" value=""/>
        <input type="hidden" id="e3NpsInput" name="nps_score" value=""/>
        <input type="hidden" id="feedbackCombinedInput" name="customer_feedback" value=""/>

        <article class="e3-pass" id="e3PassCard">
          <div class="e3-pass-upper">
            {_render_pass_header(brand_name, branch_name, pass_code)}

            <div class="e3-flight-strip">
              <div class="e3-flight-cell">
                <label>Thực khách</label>
                <span data-slot="guest_name">{_esc(guest_display)}</span>
              </div>
              <div class="e3-flight-cell">
                <label>Vị trí</label>
                <span data-slot="table_name">{_esc(location_display)}</span>
              </div>
              <div class="e3-flight-cell">
                <label>{_esc(col3_label)}</label>
                <span data-slot="{'cashier_name' if is_pos else 'visit_time'}">{_esc(col3_value)}</span>
              </div>
            </div>

            {bill_html}

            <div class="e3-body">
              {server_alert_html}

              <!-- 01. CSAT (1-5) -->
              <section class="e3-block" id="e3SecCsat">
                <div class="e3-label-row">
                  <span class="e3-eyebrow">01 · Trải nghiệm hôm nay</span>
                  <span class="e3-eyebrow" id="e3CsatBadge">--/5</span>
                </div>
                <h2 class="e3-q" data-slot="csat_question">{_esc(csat_q)}</h2>
                <div class="e3-seg-tray" id="e3StarsGroup" role="radiogroup" aria-label="Đánh giá 1 đến 5 sao">
                  <div class="e3-seg-inner">
                    <div class="e3-seg-pill" id="e3SegPill"></div>
                    {seg_btns}
                  </div>
                </div>
                <p class="e3-csat-caption" id="e3CsatCaption">{_esc(E3_CLIENT_CONFIG['csatCaptions']['0'])}</p>
                <div class="e3-field-alert" id="e3CsatAlert" role="alert">
                  {_svg_alert(14)}<span>Quý khách chạm chọn số sao trước khi xác nhận vé nhé.</span>
                </div>
              </section>

              <!-- 02. NPS (0-10) -->
              <section class="e3-block" id="e3SecNps">
                <div class="e3-label-row">
                  <span class="e3-eyebrow">02 · Sẵn lòng giới thiệu</span>
                  <span class="e3-eyebrow" id="e3NpsReadout">--/10</span>
                </div>
                <h2 class="e3-q" data-slot="nps_question">{_esc(nps_q)}</h2>
                <div class="e3-slider-stage" id="e3SliderStage">
                  <div class="e3-float-pill" id="e3FloatPill">Kéo thanh trượt hoặc chạm 0–10</div>
                  <div class="e3-range-track-wrap">
                    <input type="range" class="e3-range-input is-unpicked" id="e3NpsRange" min="0" max="10" step="1" value="5" aria-label="Điểm giới thiệu 0 đến 10"/>
                  </div>
                  <div class="e3-ticks-row" id="e3TicksRow">{tick_btns}</div>
                  <div class="e3-slider-anchors">
                    <span>0 · Không giới thiệu</span>
                    <span>10 · Rất sẵn lòng</span>
                  </div>
                </div>
                <div class="e3-field-alert" id="e3NpsAlert" role="alert">
                  {_svg_alert(14)}<span>Vui lòng kéo thanh trượt hoặc chạm điểm 0 – 10.</span>
                </div>
              </section>

              <!-- 03. QUICK TAGS + NOTE -->
              <section class="e3-block">
                <div class="e3-label-row">
                  <span class="e3-eyebrow">03 · Góp ý nhanh</span>
                </div>
                <div class="e3-tags" id="e3TagsWrap" data-slot="quick_tags_by_tier"></div>
                <div class="e3-note-collapse" id="e3NoteCollapse">
                  <div class="e3-note-collapse-inner">
                    <textarea class="e3-textarea" id="e3NoteInput" placeholder="{_esc(fb_placeholder)}"></textarea>
                  </div>
                </div>
              </section>

              <!-- 04. OPTIONAL CONTACT (3 FIELDS: NAME, PHONE, EMAIL) -->
              <section class="e3-block">
                <div class="e3-label-row">
                  <span class="e3-eyebrow">04 · Thông tin liên hệ (tùy chọn)</span>
                </div>
                <div class="e3-fields">
                  <input type="text" class="e3-input" id="e3NameInput" name="customer_name" value="{_esc(cust_name_val)}" placeholder="Tên Quý khách" aria-label="Tên Quý khách"/>
                  <input type="tel" class="e3-input" id="e3PhoneInput" name="customer_phone" value="{_esc(cust_phone_val)}" placeholder="Số điện thoại" aria-label="Số điện thoại"/>
                  <input type="email" class="e3-input e3-input-full" id="e3EmailInput" name="customer_email" value="{_esc(cust_email_val)}" placeholder="Địa chỉ Email (không bắt buộc)" aria-label="Địa chỉ Email"/>
                </div>
              </section>
            </div>
          </div>

          <!-- PERFORATION & TEAR RUNNER -->
          <div class="e3-perforation" aria-hidden="true">
            <div class="e3-tear-track">
              <div class="e3-tear-line"></div>
              <div class="e3-tear-cut-glow"></div>
              <span class="e3-tear-scissors-runner">{_svg_scissors(11)}</span>
            </div>
          </div>

          <!-- DETACHABLE STUB (NO VOUCHER CODE) -->
          <footer class="e3-stub">
            <div class="e3-stub-perk">
              <div>
                <div class="e3-stub-label" id="e3StubLabel" data-slot="perk_eyebrow">{_esc(stub_default['eyebrow'])}</div>
                <div class="e3-stub-desc" id="e3StubDesc" data-slot="perk_desc">{_esc(stub_default['desc'])}</div>
              </div>
            </div>
            <button type="submit" class="e3-submit-btn" id="e3SubmitBtn">
              {_svg_scissors(15)}
              <span id="e3SubmitBtnLabel">Xác nhận &amp; Xé cuống vé</span>
            </button>
          </footer>
        </article>
      </form>
    """

    page_title = f"Đánh giá trải nghiệm | {branch_name}"
    return render_full_page(page_title, card_html, include_js=True, config_data=E3_CLIENT_CONFIG)


# =============================================================================
# 2. THANKS STATE (PHƯƠNG ÁN A: VERIFIED DINING SEAL)
# =============================================================================
def render_thanks_card(survey, already_submitted=False):
    env = survey.env if survey else None
    pos_order = survey.pos_order_id if survey else None
    brand_name, branch_name, _ = _resolve_brand_and_branch(env=env, survey=survey, pos_order=pos_order)

    if pos_order:
        pass_code = pos_order.pos_reference or pos_order.name or 'HÓA ĐƠN POS'
    elif getattr(survey, 'table_no', False):
        pass_code = f"BÀN {survey.table_no.strip().upper()}"
    elif survey and survey.source == 'qr_static':
        pass_code = 'QR TẠI BÀN'
    else:
        pass_code = 'PHIẾU PHẢN HỒI'

    guest = (survey.partner_name or '').strip() if survey else ''
    guest = guest or 'Quý khách'
    csat_int = int(survey.csat_score or 5) if survey else 5
    nps_val = survey.nps_score if (survey and survey.nps_score is not False) else 10
    feedback_raw = (survey.customer_feedback or '').strip() if survey else ''
    is_warning_zone = (csat_int == 3 and nps_val is not None and nps_val is not False and int(nps_val) <= 4)
    is_low = csat_int <= 2 or is_warning_zone

    sparks = ''
    if not is_low:
        sparks = (
            '<span class="e3-spark"></span>'
            '<span class="e3-spark is-gold"></span>'
            '<span class="e3-spark"></span>'
            '<span class="e3-spark is-gold"></span>'
            '<span class="e3-spark"></span>'
        )

    if already_submitted:
        status_desc = f'Hệ thống đã lưu trữ an toàn đánh giá trước đó của Quý khách tại {branch_name}.'
    elif is_low:
        status_desc = f'Nhà hàng chân thành xin lỗi vì trải nghiệm chưa trọn vẹn. Quản lý {branch_name} đã tiếp nhận và sẽ ưu tiên liên hệ lắng nghe trực tiếp.'
    elif csat_int == 3:
        status_desc = f'Cảm ơn Quý khách đã góp ý thẳng thắn để {branch_name} hoàn thiện dịch vụ tốt hơn mỗi ngày.'
    else:
        status_desc = f'Phản hồi của Quý khách đã được chuyển trực tiếp tới đội ngũ quản lý {branch_name}.'

    feedback_block = ''
    if feedback_raw:
        chips = [part.strip() for part in feedback_raw.split(';') if part.strip()]
        if chips:
            chips_html = ''.join(
                f'<span class="e3-chip is-selected" style="cursor:default;">{_esc(c)}</span>'
                for c in chips[:6]
            )
            feedback_block = f'<div class="e3-tags" style="margin-top:0;">{chips_html}</div>'
        else:
            feedback_block = f'<div class="e3-quote-note">"{_esc(feedback_raw)}"</div>'

    dt_label = _format_dt_full(env, getattr(survey, 'completed_date', None) if survey else None)
    if is_low:
        seal_title = 'ĐÃ CHUYỂN QUẢN LÝ CHI NHÁNH'
        seal_meta = f'{dt_label} · ƯU TIÊN PHẢN HỒI'
        closing_msg = f'Ban Quản lý {branch_name} trân trọng từng góp ý của Quý khách.'
    else:
        seal_title = 'ĐÃ TIẾP NHẬN AN TOÀN'
        seal_meta = f'{dt_label} · {branch_name.upper()}'
        closing_msg = f'Hẹn sớm được đón tiếp Quý khách trở lại tại {branch_name}.'

    body_html = f"""
      <div class="e3-stamp-wrap">
        <div class="e3-stamp-verified">{_svg_check(12)}<span>CUỐNG VÉ ĐÃ XÁC NHẬN</span></div>
        {sparks}
      </div>
      <h2 class="e3-status-title">Cảm ơn {_esc(guest)} đã chia sẻ</h2>
      <p class="e3-status-desc">{_esc(status_desc)}</p>
      <div class="e3-summary-box">
        <div class="e3-summary-kpis">
          <div><div class="e3-eyebrow">Hài lòng</div><div class="e3-kpi-val">{csat_int}/5 sao</div></div>
          <div><div class="e3-eyebrow">Giới thiệu</div><div class="e3-kpi-val">{nps_val}/10 điểm</div></div>
        </div>
        {feedback_block}
      </div>
    """

    stub_html = f"""
      {_render_seal_box(seal_title, seal_meta, _svg_shield_check(13))}
      <div class="e3-stub-closing">{_esc(closing_msg)}</div>
    """

    return f"""
      <article class="e3-pass">
        <div class="e3-pass-upper">
          {_render_pass_header(brand_name, branch_name, pass_code)}
          <div class="e3-body">{body_html}</div>
        </div>
        <div class="e3-perforation" aria-hidden="true">
          <div class="e3-tear-track"><div class="e3-tear-line"></div></div>
        </div>
        <footer class="e3-stub">{stub_html}</footer>
      </article>
    """


def render_thanks_page(survey, already_submitted=False):
    _, branch_name, _ = _resolve_brand_and_branch(
        env=survey.env if survey else None,
        survey=survey,
        pos_order=survey.pos_order_id if survey else None,
    )
    return render_full_page(f"Cảm ơn Quý khách | {branch_name}", render_thanks_card(survey, already_submitted=already_submitted))


# =============================================================================
# 3. BILL-USED STATE (1 BILL - 1 REVIEW + PHƯƠNG ÁN A SEAL)
# =============================================================================
def render_bill_used_card(pos_order, survey=None):
    env = pos_order.env if pos_order else None
    brand_name, branch_name, _ = _resolve_brand_and_branch(env=env, survey=survey, pos_order=pos_order)
    bill_ref = (pos_order.pos_reference or pos_order.name or 'Hóa đơn POS') if pos_order else 'Hóa đơn POS'
    guest = (
        (survey.partner_name if survey else '')
        or (pos_order.partner_id.name if pos_order and pos_order.partner_id else '')
        or 'Quý khách'
    )
    dt_label = _format_dt_full(env, getattr(survey, 'completed_date', None) if survey else getattr(pos_order, 'date_order', None))

    score_row = ''
    if survey and survey.csat_score:
        nps_disp = survey.nps_score if survey.nps_score is not False else '--'
        score_row = f'<div><strong>Mức điểm đã gửi:</strong> {int(survey.csat_score)}/5 sao · {nps_disp}/10 điểm</div>'

    body_html = f"""
      <div class="e3-stamp-wrap"><div class="e3-stamp-verified">{_svg_receipt(13)}<span>VÉ HÓA ĐƠN ĐÃ SỬ DỤNG</span></div></div>
      <h2 class="e3-status-title">Hóa đơn {_esc(bill_ref)} đã hoàn tất đánh giá</h2>
      <p class="e3-status-desc">Cảm ơn {_esc(guest)} đã gửi chia sẻ cho bữa ăn tại {_esc(branch_name)}. Mỗi hóa đơn chỉ áp dụng một lượt gửi góp ý để đảm bảo tính khách quan.</p>
      <div class="e3-summary-box">
        <div><strong>Hóa đơn:</strong> {_esc(bill_ref)}</div>
        <div><strong>Chi nhánh:</strong> {_esc(branch_name)}</div>
        <div><strong>Thời gian ghi nhận:</strong> {_esc(dt_label)}</div>
        {score_row}
      </div>
    """

    stub_html = f"""
      {_render_seal_box('ĐÃ XÁC THỰC · 1 HÓA ĐƠN / 1 LƯỢT', f'{bill_ref.upper()} · ĐÃ LƯU', _svg_shield_check(13))}
      <div class="e3-stub-closing">Chân thành cảm ơn Quý khách đã luôn đồng hành cùng {_esc(branch_name)}.</div>
    """

    return f"""
      <article class="e3-pass">
        <div class="e3-pass-upper">
          {_render_pass_header(brand_name, branch_name, bill_ref)}
          <div class="e3-body">{body_html}</div>
        </div>
        <div class="e3-perforation" aria-hidden="true">
          <div class="e3-tear-track"><div class="e3-tear-line"></div></div>
        </div>
        <footer class="e3-stub">{stub_html}</footer>
      </article>
    """


def render_bill_used_page(pos_order, survey=None):
    bill_ref = (pos_order.pos_reference or pos_order.name or 'Hóa đơn POS') if pos_order else 'Hóa đơn POS'
    return render_full_page(f"Hóa đơn đã đánh giá | {bill_ref}", render_bill_used_card(pos_order, survey=survey))


# =============================================================================
# 4. COOLDOWN-12H STATE (STATIC QR ANTI-SPAM + PHƯƠNG ÁN A SEAL)
# =============================================================================
def render_cooldown_12h_card(branch_name='', table_no='', env=None, branch=None, last_dt=None):
    brand_name, resolved_branch_name, _ = _resolve_brand_and_branch(env=env, branch=branch)
    final_branch = branch_name or resolved_branch_name
    clean_table = (table_no or '').strip()
    pass_code = f'BÀN {clean_table.upper()}' if clean_table else 'QR TẠI BÀN'
    location_str = f'Bàn {clean_table} · {final_branch}' if clean_table else final_branch
    dt_label = _format_dt_full(env, last_dt)

    body_html = f"""
      <div class="e3-stamp-wrap"><div class="e3-stamp-verified">{_svg_clock(13)}<span>ĐÃ CHECK-IN GẦN ĐÂY</span></div></div>
      <h2 class="e3-status-title">Quý khách đã gửi đánh giá gần đây</h2>
      <p class="e3-status-desc">Hệ thống đã ghi nhận ý kiến phản hồi của Quý khách trong 12 giờ qua tại {_esc(final_branch)}. Mỗi thực khách chỉ cần gửi đánh giá 1 lần cho mỗi bữa ăn.</p>
      <div class="e3-summary-box">
        <div><strong>Vị trí:</strong> {_esc(location_str)}</div>
        <div><strong>Ghi nhận:</strong> {_esc(dt_label)}</div>
        <div><strong>Trạng thái:</strong> Quản lý chi nhánh đã tiếp nhận</div>
      </div>
    """

    stub_html = f"""
      {_render_seal_box('BẢO MẬT · CHỐNG LẶP 12 GIỜ', f'{final_branch.upper()} · ĐÃ GHI NHẬN', _svg_shield_check(13))}
      <div class="e3-stub-closing">Nếu cần hỗ trợ ngay tại bàn, Quý khách vui lòng báo nhân viên phục vụ để kết nối Quản lý trực ca.</div>
    """

    return f"""
      <article class="e3-pass">
        <div class="e3-pass-upper">
          {_render_pass_header(brand_name, final_branch, pass_code)}
          <div class="e3-body">{body_html}</div>
        </div>
        <div class="e3-perforation" aria-hidden="true">
          <div class="e3-tear-track"><div class="e3-tear-line"></div></div>
        </div>
        <footer class="e3-stub">{stub_html}</footer>
      </article>
    """


def render_cooldown_12h_page(branch_name='', table_no='', env=None, branch=None, last_dt=None):
    final_branch = branch_name or (branch.name if branch else 'F&B Customer Care')
    card = render_cooldown_12h_card(branch_name=final_branch, table_no=table_no, env=env, branch=branch, last_dt=last_dt)
    return render_full_page(f"Đã gửi đánh giá gần đây | {final_branch}", card)


# =============================================================================
# 5. EXPIRED QR STATE
# =============================================================================
def render_expired_qr_page(branch_name='', env=None, branch=None):
    brand_name, resolved_branch_name, _ = _resolve_brand_and_branch(env=env, branch=branch)
    final_branch = branch_name or resolved_branch_name

    body_html = f"""
      <div class="e3-stamp-wrap"><div class="e3-stamp-verified">{_svg_qr_expired(13)}<span>MÃ QR ĐÃ ĐỔI PHIÊN</span></div></div>
      <h2 class="e3-status-title">Mã QR tại bàn đã được làm mới</h2>
      <p class="e3-status-desc">Mã QR tại {_esc(final_branch)} đã được cập nhật định kỳ để bảo mật. Phiên đánh giá gắn với mã QR cũ đã kết thúc thời gian chuyển tiếp.</p>
      <div class="e3-summary-box">
        <div><strong>Chi nhánh:</strong> {_esc(final_branch)}</div>
        <div><strong>Trạng thái:</strong> Mã phiên cũ đã hết hiệu lực</div>
      </div>
    """

    stub_html = f"""
      {_render_seal_box('HẾT HIỆU LỰC CHUYỂN TIẾP', 'VUI LÒNG QUÉT MÃ QR MỚI', _svg_qr_expired(13))}
      <div class="e3-stub-closing">Quý khách vui lòng quét mã QR mới trên hóa đơn thanh toán hoặc thông báo nhân viên phục vụ hỗ trợ.</div>
    """

    card_html = f"""
      <article class="e3-pass">
        <div class="e3-pass-upper">
          {_render_pass_header(brand_name, final_branch, 'HẾT HẠN')}
          <div class="e3-body">{body_html}</div>
        </div>
        <div class="e3-perforation" aria-hidden="true">
          <div class="e3-tear-track"><div class="e3-tear-line"></div></div>
        </div>
        <footer class="e3-stub">{stub_html}</footer>
      </article>
    """
    return render_full_page(f"Mã QR đã hết hạn | {final_branch}", card_html)


# =============================================================================
# 6. 404 NOT FOUND STATE (ZERO INTERNAL CODE / TOKEN LEAK - L19)
# =============================================================================
def render_friendly_404_page():
    body_html = f"""
      <div class="e3-404-hero">404</div>
      <div class="e3-stamp-wrap"><div class="e3-stamp-verified">{_svg_compass(13)}<span>KHÔNG TÌM THẤY MÃ VÉ</span></div></div>
      <h2 class="e3-status-title">Rất tiếc, liên kết này không còn hoạt động</h2>
      <p class="e3-status-desc">Có thể đường dẫn bị thiếu ký tự khi sao chép, phiếu khảo sát đã hết hạn, hoặc hóa đơn không thuộc phạm vi đánh giá.</p>
    """

    stub_html = f"""
      {_render_seal_box('LIÊN KẾT KHÔNG HỢP LỆ', 'F&B CUSTOMER CARE PORTAL', _svg_compass(13))}
      <div class="e3-stub-closing">Quý khách vui lòng kiểm tra lại liên kết hoặc quét mã QR mới nhất tại quầy thu ngân.</div>
    """

    card_html = f"""
      <article class="e3-pass">
        <div class="e3-pass-upper">
          {_render_pass_header('Hệ thống Nhà hàng F&B', 'Cổng Chăm sóc Khách hàng', '404')}
          <div class="e3-body">{body_html}</div>
        </div>
        <div class="e3-perforation" aria-hidden="true">
          <div class="e3-tear-track"><div class="e3-tear-line"></div></div>
        </div>
        <footer class="e3-stub">{stub_html}</footer>
      </article>
    """
    return render_full_page('Không tìm thấy phiếu khảo sát | F&B Customer Care', card_html)
