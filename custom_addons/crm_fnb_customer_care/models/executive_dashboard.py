# -*- coding: utf-8 -*-
import logging
from datetime import date, datetime, time, timedelta
import pytz
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)


def _clamp(value, lo=0.0, hi=100.0):
    return max(lo, min(hi, float(value)))


def _safe_round(value, ndigits=2):
    if value is None:
        return None
    return round(float(value), ndigits)


def _safe_pct(numerator, denominator, ndigits=2):
    if not denominator:
        return 0.0
    return round((float(numerator) / float(denominator)) * 100.0, ndigits)


class CrmFnbExecutiveDashboard(models.AbstractModel):
    _name = 'crm.fnb.executive.dashboard'
    _description = 'BOD Executive Dashboard Metrics Service'

    _ALLOWED_PRESETS = {'mtd', 'wtd', 'qtd', 'ytd', 'custom'}
    _ALLOWED_WINDOWS = {30, 60}
    _DUAL_SCORE_THRESHOLD = 75.0
    _BUSINESS_WEIGHTS = {
        'net_revenue_kpi': 0.45,
        'aov_kpi': 0.20,
        'repeat_rate': 0.20,
        'leakage_control': 0.15,
    }
    _CX_WEIGHTS = {
        'csat': 0.35,
        'sla_compliance': 0.25,
        'recovery_rate': 0.25,
        'nps': 0.15,
    }

    # =========================================================================
    # Helpers: Translation, Timezone, Period, Envelope & Stage Roles
    # =========================================================================
    def _extract_translated(self, value, lang=None):
        """Decode Odoo 19 JSONB translated column safely into plain string."""
        if not value:
            return ''
        if isinstance(value, dict):
            candidates = []
            if lang:
                candidates.append(lang)
            candidates.extend(['vi_VN', 'en_US'])
            for key in candidates:
                if value.get(key):
                    return str(value[key])
            for v in value.values():
                if v:
                    return str(v)
            return ''
        return str(value)

    def _get_tz_name(self):
        return self.env.context.get('tz') or self.env.user.tz or 'Asia/Ho_Chi_Minh'

    def _get_local_today(self, tz_name):
        try:
            tz = pytz.timezone(tz_name or 'Asia/Ho_Chi_Minh')
        except Exception:
            tz = pytz.timezone('Asia/Ho_Chi_Minh')
        return datetime.now(tz).date()

    def _local_dates_to_utc_range(self, date_from, date_to, tz_name):
        return self.env['crm.fnb.kpi.target']._local_dates_to_utc_range(date_from, date_to, tz_name)

    def _resolve_period(self, period_preset, date_from, date_to, tz_name):
        preset = (period_preset or 'mtd').strip().lower()
        if preset not in self._ALLOWED_PRESETS:
            raise UserError(_("Tham số period_preset không hợp lệ: %s. Chỉ chấp nhận mtd, wtd, qtd, ytd, custom.") % preset)

        today = self._get_local_today(tz_name)
        if preset == 'mtd':
            d_from = date(today.year, today.month, 1)
            d_to = today
        elif preset == 'wtd':
            d_from = today - timedelta(days=today.weekday())
            d_to = today
        elif preset == 'qtd':
            q_month = ((today.month - 1) // 3) * 3 + 1
            d_from = date(today.year, q_month, 1)
            d_to = today
        elif preset == 'ytd':
            d_from = date(today.year, 1, 1)
            d_to = today
        else:
            if not date_from or not date_to:
                raise UserError(_("Khi period_preset='custom', bắt buộc truyền đủ date_from và date_to."))
            try:
                d_from = date_from if isinstance(date_from, date) else fields.Date.from_string(str(date_from))
                d_to = date_to if isinstance(date_to, date) else fields.Date.from_string(str(date_to))
            except Exception as exc:
                raise UserError(_("Định dạng ngày không hợp lệ (cần YYYY-MM-DD).")) from exc
            if not d_from or not d_to:
                raise UserError(_("Định dạng ngày không hợp lệ (cần YYYY-MM-DD)."))
            if d_from > d_to:
                raise UserError(_("Ngày bắt đầu (date_from) không được lớn hơn ngày kết thúc (date_to)."))

        span_days = (d_to - d_from).days + 1
        prev_to = d_from - timedelta(days=1)
        prev_from = prev_to - timedelta(days=span_days - 1)

        dt_utc_start, dt_utc_end_excl = self._local_dates_to_utc_range(d_from, d_to, tz_name)
        prev_utc_start, prev_utc_end_excl = self._local_dates_to_utc_range(prev_from, prev_to, tz_name)
        return {
            'preset': preset,
            'today': today,
            'date_from': d_from,
            'date_to': d_to,
            'prev_date_from': prev_from,
            'prev_date_to': prev_to,
            'dt_utc_start': dt_utc_start,
            'dt_utc_end_excl': dt_utc_end_excl,
            'prev_utc_start': prev_utc_start,
            'prev_utc_end_excl': prev_utc_end_excl,
        }

    def _get_stage_ids_by_role(self):
        """Resolve dynamic ticket stage IDs without querying non-stored stage_code."""
        Ticket = self.env['crm.fnb.ticket'].sudo()
        Stage = self.env['crm.fnb.ticket.stage'].sudo()
        role_map = Ticket._get_stage_role_map()
        stages = Stage.search([])
        closed_ids = [s.id for s in stages if s.is_closed]
        resolved_ids = [sid for sid, role in role_map.items() if role == 'resolved' and sid not in closed_ids]
        resolved_or_closed_ids = sorted(set(resolved_ids + closed_ids))
        return {
            'closed_ids': closed_ids or [-1],
            'resolved_ids': resolved_ids or [-1],
            'resolved_or_closed_ids': resolved_or_closed_ids or [-1],
        }

    def _find_kpi_target(self, kpi_metric, d_from, d_to, scope_branch_id):
        """Find best matching crm.fnb.kpi.target for the period & scope."""
        if not kpi_metric:
            return self.env['crm.fnb.kpi.target']
        domain = [
            ('kpi_metric', '=', kpi_metric),
            ('date_from', '<=', d_to),
            ('date_to', '>=', d_from),
        ]
        if scope_branch_id:
            domain.append(('branch_id', '=', scope_branch_id))
        else:
            domain.append(('branch_id', '=', False))
        return self.env['crm.fnb.kpi.target'].sudo().search(domain, order='date_from desc, id desc', limit=1)

    def _build_kpi_envelope(
        self,
        current,
        previous,
        today,
        d_from,
        d_to,
        kpi_metric=None,
        scope_branch_id=None,
        higher_is_better=True,
        ndigits=2,
        target_rec=None,
    ):
        cur_val = _safe_round(current, ndigits)
        prev_val = _safe_round(previous, ndigits)

        delta_abs = None
        delta_pct = None
        if cur_val is not None and prev_val is not None:
            delta_abs = round(cur_val - prev_val, ndigits)
            if prev_val > 0:
                delta_pct = round(((cur_val - prev_val) / prev_val) * 100.0, 1)

        if target_rec is None and kpi_metric:
            target_rec = self._find_kpi_target(kpi_metric, d_from, d_to, scope_branch_id)

        is_period_ended = bool(d_to < today)
        if target_rec and target_rec.exists():
            is_period_ended = bool(target_rec.date_to and target_rec.date_to < today)
            t_val = float(target_rec.target_value or 0.0)
            min_th = float(target_rec.min_threshold) if target_rec.min_threshold else None
            ach = None
            if cur_val is not None:
                if kpi_metric == 'nps':
                    t_norm = t_val + 100.0
                    c_norm = cur_val + 100.0
                    ach = round((c_norm / t_norm) * 100.0, 1) if t_norm > 0 else (100.0 if cur_val >= t_val else 0.0)
                elif not higher_is_better:
                    if cur_val > 0 and t_val > 0:
                        ach = round((t_val / cur_val) * 100.0, 1)
                    elif cur_val == 0:
                        ach = 100.0
                    else:
                        ach = 0.0
                else:
                    ach = round((cur_val / t_val) * 100.0, 1) if t_val > 0 else 0.0

            is_over = (ach is not None and ach >= 100.0)
            if is_over:
                p_state = 'achieved'
            elif not is_period_ended:
                # P_HUMAN rule: NEVER emit warning or failed mid-period
                p_state = 'in_progress'
            else:
                if not higher_is_better:
                    is_warn = bool(min_th is not None and cur_val is not None and cur_val <= min_th)
                else:
                    is_warn = bool(min_th is not None and cur_val is not None and cur_val >= min_th)
                p_state = 'warning' if is_warn else 'failed'

            return {
                'current': cur_val,
                'previous': prev_val,
                'delta_abs': delta_abs,
                'delta_pct': delta_pct,
                'target': _safe_round(t_val, ndigits),
                'min_threshold': _safe_round(min_th, ndigits),
                'achievement_rate': ach,
                'is_overachieved': is_over,
                'p_human_state': p_state,
                'is_period_ended': is_period_ended,
                'lock_status': target_rec.lock_status or ('locked' if target_rec.is_locked else 'open'),
                'target_record_id': target_rec.id,
            }

        return {
            'current': cur_val,
            'previous': prev_val,
            'delta_abs': delta_abs,
            'delta_pct': delta_pct,
            'target': None,
            'min_threshold': None,
            'achievement_rate': None,
            'is_overachieved': None,
            'p_human_state': None,
            'is_period_ended': is_period_ended,
            'lock_status': None,
            'target_record_id': None,
        }

    # =========================================================================
    # Primary RPC Endpoint
    # =========================================================================
    @api.model
    def get_bod_metrics(
        self,
        date_from=None,
        date_to=None,
        period_preset='mtd',
        branch_id=None,
        recovery_window_days=30,
    ):
        """Return deterministic real-time BOD metrics payload (17 locked metrics + 4 UI extensions)."""
        user = self.env.user
        is_executive = (
            user.has_group('crm_fnb_customer_care.group_fnb_om')
            or user.has_group('crm_fnb_customer_care.group_fnb_admin')
            or user.has_group('base.group_system')
        )
        if not is_executive:
            raise AccessError(_('Bạn không có quyền truy cập dữ liệu chỉ số điều hành BOD/OM.'))

        try:
            window_days = int(recovery_window_days) if recovery_window_days is not None else 30
        except (TypeError, ValueError) as exc:
            raise UserError(_("Tham số recovery_window_days phải là số nguyên (30 hoặc 60).")) from exc
        if window_days not in self._ALLOWED_WINDOWS:
            raise UserError(_("Tham số recovery_window_days chỉ chấp nhận 30 hoặc 60."))

        tz_name = self._get_tz_name()
        lang = self.env.lang or user.lang or 'vi_VN'
        period = self._resolve_period(period_preset, date_from, date_to, tz_name)

        all_branches = self.env['fnb.branch'].sudo().search([('active', '=', True)], order='code asc, id asc')
        all_active_branch_ids = all_branches.ids

        selected_branch_id = None
        if branch_id is not None and branch_id is not False and str(branch_id).strip() != '':
            try:
                selected_branch_id = int(branch_id)
            except (TypeError, ValueError) as exc:
                raise AccessError(_('Chi nhánh không hợp lệ.')) from exc
            if selected_branch_id not in all_active_branch_ids:
                raise AccessError(_('Chi nhánh không tồn tại hoặc đã ngừng hoạt động.'))
            effective_branch_ids = [selected_branch_id]
            scope_mode = 'single_branch'
        else:
            effective_branch_ids = all_active_branch_ids or [-1]
            scope_mode = 'chain'

        dt_s = period['dt_utc_start']
        dt_e = period['dt_utc_end_excl']
        pdt_s = period['prev_utc_start']
        pdt_e = period['prev_utc_end_excl']
        d_from = period['date_from']
        d_to = period['date_to']
        pd_from = period['prev_date_from']
        pd_to = period['prev_date_to']
        today = period['today']

        # Flush any pending ORM writes in the current transaction so SQL aggregates are 100% real-time
        self.env.flush_all()

        stage_info = self._get_stage_ids_by_role()
        # Use resolved + closed for incident resolution check; closed for open-ticket backlog
        closed_stage_ids = stage_info['closed_ids']
        resolved_or_closed_ids = stage_info['resolved_or_closed_ids']

        # ---------------------------------------------------------------------
        # PILLAR 1: POS BUSINESS, PROFITABILITY & INCIDENT ECONOMICS (B01-B05)
        # ---------------------------------------------------------------------
        cur_p1 = self._compute_pillar_1_snapshot(effective_branch_ids, dt_s, dt_e, resolved_or_closed_ids)
        prev_p1 = self._compute_pillar_1_snapshot(effective_branch_ids, pdt_s, pdt_e, resolved_or_closed_ids)

        b01_net_rev_env = self._build_kpi_envelope(
            cur_p1['net_revenue'], prev_p1['net_revenue'], today, d_from, d_to,
            kpi_metric='net_revenue', scope_branch_id=selected_branch_id, ndigits=2,
        )
        net_rev_cur = cur_p1['net_revenue']
        b01_net_revenue = {
            'total': b01_net_rev_env,
            'breakdown': {
                'member_revenue': round(cur_p1['member_revenue'], 2),
                'walkin_revenue': round(cur_p1['walkin_revenue'], 2),
                'b2b_revenue': round(cur_p1['b2b_revenue'], 2),
                'gross_revenue': round(cur_p1['gross_revenue'], 2),
                'member_share_pct': _safe_pct(cur_p1['member_revenue'], net_rev_cur, 2) if net_rev_cur > 0 else 0.0,
                'walkin_share_pct': _safe_pct(cur_p1['walkin_revenue'], net_rev_cur, 2) if net_rev_cur > 0 else 0.0,
                'b2b_share_pct': _safe_pct(cur_p1['b2b_revenue'], net_rev_cur, 2) if net_rev_cur > 0 else 0.0,
            },
        }

        has_cost = cur_p1['has_cost_data']
        prev_has_cost = prev_p1['has_cost_data']
        b02_gross_margin = {
            'has_cost_data': has_cost,
            'fallback_reason': None if has_cost else 'missing_standard_price',
            'gross_profit': self._build_kpi_envelope(
                cur_p1['gross_profit'] if has_cost else None,
                prev_p1['gross_profit'] if prev_has_cost else None,
                today, d_from, d_to, ndigits=2,
            ),
            'margin_pct': self._build_kpi_envelope(
                cur_p1['margin_pct'] if has_cost else None,
                prev_p1['margin_pct'] if prev_has_cost else None,
                today, d_from, d_to, ndigits=2,
            ),
            'total_cost': round(cur_p1['total_cost'], 2),
            'total_price_subtotal': round(cur_p1['total_price_subtotal'], 2),
        }

        b03_aov_orders = {
            'aov': self._build_kpi_envelope(
                cur_p1['aov'], prev_p1['aov'], today, d_from, d_to,
                kpi_metric='aov', scope_branch_id=selected_branch_id, ndigits=2,
            ),
            'valid_order_count': self._build_kpi_envelope(
                cur_p1['valid_order_count'], prev_p1['valid_order_count'], today, d_from, d_to, ndigits=0,
            ),
        }
        b03_aov_orders['valid_order_count']['current'] = int(cur_p1['valid_order_count'])
        b03_aov_orders['valid_order_count']['previous'] = int(prev_p1['valid_order_count'])

        b04_refunds = {
            'refund_order_count': int(cur_p1['refund_order_count']),
            'refund_amount': round(cur_p1['refund_amount'], 2),
            'gross_revenue': round(cur_p1['gross_revenue'], 2),
            'refund_rate_pct': self._build_kpi_envelope(
                cur_p1['refund_rate_pct'], prev_p1['refund_rate_pct'], today, d_from, d_to, ndigits=2,
            ),
        }

        b05_incident_orders = {
            'incident_order_count': int(cur_p1['incident_order_count']),
            'valid_order_count': int(cur_p1['valid_order_count']),
            'incident_order_rate_pct': self._build_kpi_envelope(
                cur_p1['incident_order_rate_pct'], prev_p1['incident_order_rate_pct'], today, d_from, d_to, ndigits=2,
            ),
            'impacted_revenue': self._build_kpi_envelope(
                cur_p1['impacted_revenue'], prev_p1['impacted_revenue'], today, d_from, d_to, ndigits=2,
            ),
            'incident_resolved_count': int(cur_p1['incident_resolved_count']),
            'incident_on_time_count': int(cur_p1['incident_on_time_count']),
            'incident_resolution_rate_pct': _safe_pct(cur_p1['incident_resolved_count'], cur_p1['incident_order_count'], 2),
            'incident_on_time_rate_pct': _safe_pct(cur_p1['incident_on_time_count'], cur_p1['incident_order_count'], 2),
        }

        # ---------------------------------------------------------------------
        # PILLAR 2: CUSTOMER EQUITY, RETENTION & FORWARD CASHFLOW (C01-C04)
        # ---------------------------------------------------------------------
        c01_tier_breakdown = self._compute_c01_tier_breakdown(
            effective_branch_ids, scope_mode, dt_s, dt_e, d_from, d_to, pd_from, pd_to, today, lang,
        )
        c02_repeat_and_capture = self._compute_c02_repeat_and_capture(
            effective_branch_ids, dt_s, dt_e, pdt_s, pdt_e, d_from, d_to, today,
            cur_p1['valid_order_count'], prev_p1['valid_order_count'],
        )
        c03_revenue_at_risk = self._compute_c03_revenue_at_risk(
            effective_branch_ids, scope_mode, dt_s, dt_e, pdt_s, pdt_e, d_from, d_to, pd_to, today,
        )
        c04_care_to_pos = self._compute_c04_care_to_pos(
            effective_branch_ids, scope_mode, dt_s, dt_e, pdt_s, pdt_e, d_from, d_to, today, tz_name,
        )

        # ---------------------------------------------------------------------
        # PILLAR 3: CX & CLOSED-LOOP RECOVERY (X01-X04)
        # ---------------------------------------------------------------------
        cur_p3 = self._compute_pillar_3_snapshot(effective_branch_ids, dt_s, dt_e, window_days)
        prev_p3 = self._compute_pillar_3_snapshot(effective_branch_ids, pdt_s, pdt_e, window_days)

        cur_qr_rate = _safe_pct(cur_p1['qr_submitted_order_count'], cur_p1['valid_order_count'], 2)
        prev_qr_rate = _safe_pct(prev_p1['qr_submitted_order_count'], prev_p1['valid_order_count'], 2)
        x01_csat_and_qr = {
            'csat_avg': self._build_kpi_envelope(
                cur_p3['csat_avg'], prev_p3['csat_avg'], today, d_from, d_to,
                kpi_metric='csat_avg', scope_branch_id=selected_branch_id, ndigits=2,
            ),
            'completed_survey_count': int(cur_p3['completed_survey_count']),
            'qr_submitted_order_count': int(cur_p1['qr_submitted_order_count']),
            'qr_bill_review_rate_pct': self._build_kpi_envelope(
                cur_qr_rate, prev_qr_rate, today, d_from, d_to, ndigits=2,
            ),
        }

        x02_nps = {
            'nps': self._build_kpi_envelope(
                cur_p3['nps'], prev_p3['nps'], today, d_from, d_to,
                kpi_metric='nps', scope_branch_id=selected_branch_id, ndigits=1,
            ),
            'nps_sample_count': int(cur_p3['nps_sample_count']),
            'promoters_count': int(cur_p3['promoters_count']),
            'passives_count': int(cur_p3['passives_count']),
            'detractors_count': int(cur_p3['detractors_count']),
            'promoters_pct': _safe_pct(cur_p3['promoters_count'], cur_p3['nps_sample_count'], 1),
            'passives_pct': _safe_pct(cur_p3['passives_count'], cur_p3['nps_sample_count'], 1),
            'detractors_pct': _safe_pct(cur_p3['detractors_count'], cur_p3['nps_sample_count'], 1),
        }

        x03_sla_and_mttr = {
            'sla_compliance_pct': self._build_kpi_envelope(
                cur_p3['sla_compliance_pct'], prev_p3['sla_compliance_pct'], today, d_from, d_to,
                kpi_metric='sla_compliance', scope_branch_id=selected_branch_id, ndigits=1,
            ),
            'sla_closed_total': int(cur_p3['sla_closed_total']),
            'sla_on_time_count': int(cur_p3['sla_on_time_count']),
            'mttr_hours': self._build_kpi_envelope(
                cur_p3['mttr_hours'], prev_p3['mttr_hours'], today, d_from, d_to,
                kpi_metric='mttr_hours', scope_branch_id=selected_branch_id, higher_is_better=False, ndigits=1,
            ),
            'drilldown': {
                'mtta_minutes_avg': round(cur_p3['mtta_minutes_avg'], 1),
            },
        }

        x04_recovery_and_revenue = {
            'recovery_rate_pct': self._build_kpi_envelope(
                cur_p3['recovery_rate_pct'], prev_p3['recovery_rate_pct'], today, d_from, d_to,
                kpi_metric='recovery_rate', scope_branch_id=selected_branch_id, ndigits=1,
            ),
            'recovery_needed_closed': int(cur_p3['recovery_needed_closed']),
            'recovered_ticket_count': int(cur_p3['recovered_ticket_count']),
            'failed_ticket_count': int(cur_p3['failed_ticket_count']),
            'unreachable_ticket_count': int(cur_p3['unreachable_ticket_count']),
            'recovery_window_days': window_days,
            'recovered_partners_count': int(cur_p3['recovered_partners_count']),
            'recovered_order_count': int(cur_p3['recovered_order_count']),
            'recovered_revenue': self._build_kpi_envelope(
                cur_p3['recovered_revenue'], prev_p3['recovered_revenue'], today, d_from, d_to, ndigits=2,
            ),
            'drilldown_ds_ccre_zones': cur_p3['zones'],
        }

        # ---------------------------------------------------------------------
        # PILLAR 4: GOVERNANCE, DUAL-SCORE, PARETO & CHANNELS (G01-G04)
        # ---------------------------------------------------------------------
        g01_exceptions = self._compute_g01_exceptions(
            effective_branch_ids, scope_mode, closed_stage_ids, dt_s, dt_e,
        )
        g02_branch_dual_score = self._compute_g02_branch_dual_score(
            all_branches, dt_s, dt_e, d_from, d_to, resolved_or_closed_ids,
        )
        g03_pareto_incidents = self._compute_g03_pareto_incidents(
            effective_branch_ids, dt_s, dt_e, lang,
        )
        g04_channels_ltv = self._compute_g04_channels_ltv(
            effective_branch_ids, scope_mode, dt_s, dt_e, d_from, d_to,
        )

        # Additive UI extension (Gap #1): 14-day daily series ending on date_to
        daily_series_14d = self._compute_daily_series_14d(effective_branch_ids, d_to, tz_name)

        return {
            'meta': {
                'schema_version': '1.0.0',
                'period_preset': period['preset'],
                'date_from': d_from.isoformat(),
                'date_to': d_to.isoformat(),
                'prev_date_from': pd_from.isoformat(),
                'prev_date_to': pd_to.isoformat(),
                'dt_utc_start': dt_s.strftime('%Y-%m-%d %H:%M:%S'),
                'dt_utc_end_excl': dt_e.strftime('%Y-%m-%d %H:%M:%S'),
                'timezone': tz_name,
                'currency': 'VND',
                'scope_mode': scope_mode,
                'is_chain_wide': True,
                'branch_matrix_visible': True,
                'allowed_branch_ids': all_active_branch_ids,
                'effective_branch_ids': effective_branch_ids if all_active_branch_ids else [],
                'selected_branch_id': selected_branch_id,
                'recovery_window_days': window_days,
                'dual_score_threshold': self._DUAL_SCORE_THRESHOLD,
                'generated_at': datetime.utcnow().strftime('%Y-%m-%dT%H:%M:%SZ'),
                'daily_series_14d': daily_series_14d,
            },
            'pillar_1_pos': {
                'b01_net_revenue': b01_net_revenue,
                'b02_gross_margin': b02_gross_margin,
                'b03_aov_orders': b03_aov_orders,
                'b04_refunds': b04_refunds,
                'b05_incident_orders': b05_incident_orders,
            },
            'pillar_2_customers': {
                'c01_tier_breakdown': c01_tier_breakdown,
                'c02_repeat_and_capture': c02_repeat_and_capture,
                'c03_revenue_at_risk': c03_revenue_at_risk,
                'c04_care_to_pos': c04_care_to_pos,
            },
            'pillar_3_cx_recovery': {
                'x01_csat_and_qr': x01_csat_and_qr,
                'x02_nps': x02_nps,
                'x03_sla_and_mttr': x03_sla_and_mttr,
                'x04_recovery_and_revenue': x04_recovery_and_revenue,
            },
            'pillar_4_governance': {
                'g01_exceptions': g01_exceptions,
                'g02_branch_dual_score': g02_branch_dual_score,
                'g03_pareto_incidents': g03_pareto_incidents,
                'g04_channels_ltv': g04_channels_ltv,
            },
        }

    # =========================================================================
    # Pillar 1: POS Business, Gross Margin, Refunds & Incident Orders
    # =========================================================================
    def _compute_pillar_1_snapshot(self, branch_ids, dt_s, dt_e, resolved_or_closed_ids):
        cr = self.env.cr
        # Single aggregate over valid_paid_orders (excludes internal users, refunds flagged properly)
        cr.execute("""
            WITH valid_paid AS (
                SELECT
                    po.id,
                    po.amount_total,
                    po.partner_id,
                    po.fnb_ticket_id,
                    COALESCE(po.fnb_feedback_submitted, FALSE) AS fnb_feedback_submitted,
                    COALESCE(po.is_refund, FALSE) AS is_refund,
                    COALESCE(rp.is_company, FALSE) AS is_company
                FROM pos_order po
                LEFT JOIN res_partner rp ON rp.id = po.partner_id
                WHERE po.state IN ('paid', 'done', 'invoiced')
                  AND po.fnb_branch_id = ANY(%s)
                  AND po.date_order >= %s AND po.date_order < %s
                  AND (po.partner_id IS NULL OR COALESCE(rp.is_internal_user, FALSE) = FALSE)
            )
            SELECT
                COALESCE(SUM(amount_total), 0.0) AS net_revenue,
                COALESCE(SUM(amount_total) FILTER (WHERE amount_total > 0 AND NOT is_refund), 0.0) AS gross_revenue,
                COALESCE(SUM(amount_total) FILTER (WHERE partner_id IS NOT NULL AND is_company), 0.0) AS b2b_revenue,
                COALESCE(SUM(amount_total) FILTER (WHERE partner_id IS NOT NULL AND NOT is_company), 0.0) AS member_revenue,
                COALESCE(SUM(amount_total) FILTER (WHERE partner_id IS NULL), 0.0) AS walkin_revenue,
                COUNT(*) FILTER (WHERE amount_total > 0 AND NOT is_refund) AS valid_order_count,
                COUNT(*) FILTER (WHERE amount_total < 0 OR is_refund) AS refund_order_count,
                COALESCE(ABS(SUM(amount_total) FILTER (WHERE amount_total < 0 OR is_refund)), 0.0) AS refund_amount,
                COUNT(*) FILTER (WHERE amount_total > 0 AND NOT is_refund AND fnb_feedback_submitted) AS qr_submitted_order_count
            FROM valid_paid
        """, (branch_ids, dt_s, dt_e))
        row = cr.fetchone()
        net_revenue = float(row[0] or 0.0)
        gross_revenue = float(row[1] or 0.0)
        b2b_revenue = float(row[2] or 0.0)
        member_revenue = float(row[3] or 0.0)
        walkin_revenue = float(row[4] or 0.0)
        valid_order_count = int(row[5] or 0)
        refund_order_count = int(row[6] or 0)
        refund_amount = float(row[7] or 0.0)
        qr_submitted_order_count = int(row[8] or 0)

        # B02: Gross Profit & Margin (live DB has price_subtotal, total_cost; no margin column)
        cr.execute("""
            SELECT
                COALESCE(SUM(COALESCE(pol.price_subtotal, 0.0)), 0.0) AS total_subtotal,
                COALESCE(SUM(COALESCE(pol.total_cost, 0.0)), 0.0) AS total_cost
            FROM pos_order_line pol
            JOIN pos_order po ON po.id = pol.order_id
            LEFT JOIN res_partner rp ON rp.id = po.partner_id
            WHERE po.state IN ('paid', 'done', 'invoiced')
              AND po.fnb_branch_id = ANY(%s)
              AND po.date_order >= %s AND po.date_order < %s
              AND (po.partner_id IS NULL OR COALESCE(rp.is_internal_user, FALSE) = FALSE)
        """, (branch_ids, dt_s, dt_e))
        mrow = cr.fetchone()
        total_subtotal = float(mrow[0] or 0.0)
        total_cost = float(mrow[1] or 0.0)
        has_cost_data = total_cost > 0.0
        gross_profit = (total_subtotal - total_cost) if has_cost_data else 0.0
        margin_pct = _safe_pct(gross_profit, total_subtotal, 2) if (has_cost_data and total_subtotal != 0.0) else 0.0

        # B05: Incident orders (UNION dedup po.fnb_ticket_id and t.pos_order_id)
        cr.execute("""
            WITH valid_purchase AS (
                SELECT po.id, po.amount_total, po.fnb_ticket_id
                FROM pos_order po
                LEFT JOIN res_partner rp ON rp.id = po.partner_id
                WHERE po.state IN ('paid', 'done', 'invoiced')
                  AND po.fnb_branch_id = ANY(%s)
                  AND po.date_order >= %s AND po.date_order < %s
                  AND (po.partner_id IS NULL OR COALESCE(rp.is_internal_user, FALSE) = FALSE)
                  AND po.amount_total > 0
                  AND COALESCE(po.is_refund, FALSE) = FALSE
            ),
            links AS (
                SELECT vp.id AS order_id, t.id AS ticket_id
                FROM valid_purchase vp
                JOIN crm_fnb_ticket t ON t.id = vp.fnb_ticket_id AND t.active = TRUE
                UNION
                SELECT vp.id AS order_id, t.id AS ticket_id
                FROM valid_purchase vp
                JOIN crm_fnb_ticket t ON t.pos_order_id = vp.id AND t.active = TRUE
            ),
            per_order AS (
                SELECT
                    l.order_id,
                    vp.amount_total,
                    BOOL_AND(t.stage_id = ANY(%s)) AS all_resolved,
                    BOOL_AND(
                        t.sla_status = 'on_time'
                        OR (t.close_date IS NOT NULL AND (t.sla_deadline IS NULL OR t.close_date <= t.sla_deadline))
                    ) AS all_on_time
                FROM links l
                JOIN valid_purchase vp ON vp.id = l.order_id
                JOIN crm_fnb_ticket t ON t.id = l.ticket_id
                GROUP BY l.order_id, vp.amount_total
            )
            SELECT
                COUNT(*) AS incident_order_count,
                COALESCE(SUM(amount_total), 0.0) AS impacted_revenue,
                COUNT(*) FILTER (WHERE all_resolved) AS incident_resolved_count,
                COUNT(*) FILTER (WHERE all_on_time) AS incident_on_time_count
            FROM per_order
        """, (branch_ids, dt_s, dt_e, resolved_or_closed_ids))
        irow = cr.fetchone()
        incident_order_count = int(irow[0] or 0)
        impacted_revenue = float(irow[1] or 0.0)
        incident_resolved_count = int(irow[2] or 0)
        incident_on_time_count = int(irow[3] or 0)

        aov = round(net_revenue / valid_order_count, 2) if valid_order_count > 0 else 0.0
        refund_rate_pct = _safe_pct(refund_amount, gross_revenue, 2)
        incident_order_rate_pct = _safe_pct(incident_order_count, valid_order_count, 2)

        return {
            'net_revenue': net_revenue,
            'gross_revenue': gross_revenue,
            'b2b_revenue': b2b_revenue,
            'member_revenue': member_revenue,
            'walkin_revenue': walkin_revenue,
            'valid_order_count': valid_order_count,
            'refund_order_count': refund_order_count,
            'refund_amount': refund_amount,
            'refund_rate_pct': refund_rate_pct,
            'qr_submitted_order_count': qr_submitted_order_count,
            'total_price_subtotal': total_subtotal,
            'total_cost': total_cost,
            'has_cost_data': has_cost_data,
            'gross_profit': gross_profit,
            'margin_pct': margin_pct,
            'aov': aov,
            'incident_order_count': incident_order_count,
            'impacted_revenue': impacted_revenue,
            'incident_resolved_count': incident_resolved_count,
            'incident_on_time_count': incident_on_time_count,
            'incident_order_rate_pct': incident_order_rate_pct,
        }

    # =========================================================================
    # Pillar 2: Customer Equity, Retention, At-Risk & Care-to-POS
    # =========================================================================
    def _compute_c01_tier_breakdown(
        self, branch_ids, scope_mode, dt_s, dt_e, d_from, d_to, pd_from, pd_to, today, lang,
    ):
        cr = self.env.cr
        # Active tiers metadata (ordered by sequence asc)
        cr.execute("""
            SELECT id, name, sequence
            FROM crm_fnb_customer_tier
            WHERE active = TRUE
            ORDER BY sequence ASC, id ASC
        """)
        tier_meta = {
            r[0]: {
                'tier_id': r[0],
                'tier_name': self._extract_translated(r[1], lang),
                'tier_sequence': int(r[2] or 0),
                'is_b2b_bucket': False,
                'is_walkin_bucket': False,
                'active_customer_count': 0,
                'order_count': 0,
                'period_revenue': 0.0,
                'cumulative_spent': 0.0,
            }
            for r in cr.fetchall()
        }

        # Non-B2B identified member orders grouped by tier
        cr.execute("""
            WITH valid_paid AS (
                SELECT
                    po.id,
                    po.amount_total,
                    po.partner_id,
                    COALESCE(po.is_refund, FALSE) AS is_refund,
                    COALESCE(rp.is_company, FALSE) AS is_company,
                    rp.fnb_customer_segment AS tier_id,
                    COALESCE(rp.pos_total_spent, 0.0) AS pos_total_spent
                FROM pos_order po
                LEFT JOIN res_partner rp ON rp.id = po.partner_id
                WHERE po.state IN ('paid', 'done', 'invoiced')
                  AND po.fnb_branch_id = ANY(%s)
                  AND po.date_order >= %s AND po.date_order < %s
                  AND (po.partner_id IS NULL OR COALESCE(rp.is_internal_user, FALSE) = FALSE)
            ),
            tier_orders AS (
                SELECT
                    tier_id,
                    COUNT(DISTINCT partner_id) AS active_customer_count,
                    COUNT(DISTINCT id) FILTER (WHERE amount_total > 0 AND NOT is_refund) AS order_count,
                    COALESCE(SUM(amount_total), 0.0) AS period_revenue
                FROM valid_paid
                WHERE partner_id IS NOT NULL AND NOT is_company
                GROUP BY tier_id
            ),
            tier_spent AS (
                SELECT tier_id, COALESCE(SUM(pos_total_spent), 0.0) AS cumulative_spent
                FROM (
                    SELECT DISTINCT partner_id, tier_id, pos_total_spent
                    FROM valid_paid
                    WHERE partner_id IS NOT NULL AND NOT is_company
                ) dp
                GROUP BY tier_id
            )
            SELECT
                t_o.tier_id,
                t_o.active_customer_count,
                t_o.order_count,
                t_o.period_revenue,
                COALESCE(t_s.cumulative_spent, 0.0) AS cumulative_spent
            FROM tier_orders t_o
            LEFT JOIN tier_spent t_s ON t_s.tier_id IS NOT DISTINCT FROM t_o.tier_id
        """, (branch_ids, dt_s, dt_e))
        unassigned_row = None
        for r in cr.fetchall():
            tid, active_c, ord_c, prev_rev, cum_sp = r[0], int(r[1] or 0), int(r[2] or 0), float(r[3] or 0.0), float(r[4] or 0.0)
            if tid in tier_meta:
                tier_meta[tid]['active_customer_count'] = active_c
                tier_meta[tid]['order_count'] = ord_c
                tier_meta[tid]['period_revenue'] = round(prev_rev, 2)
                tier_meta[tid]['cumulative_spent'] = round(cum_sp, 2)
            else:
                if unassigned_row is None:
                    unassigned_row = {
                        'tier_id': tid,
                        'tier_name': 'Chưa phân hạng',
                        'tier_sequence': 9999,
                        'is_b2b_bucket': False,
                        'is_walkin_bucket': False,
                        'active_customer_count': 0,
                        'order_count': 0,
                        'period_revenue': 0.0,
                        'cumulative_spent': 0.0,
                    }
                unassigned_row['active_customer_count'] += active_c
                unassigned_row['order_count'] += ord_c
                unassigned_row['period_revenue'] = round(unassigned_row['period_revenue'] + prev_rev, 2)
                unassigned_row['cumulative_spent'] = round(unassigned_row['cumulative_spent'] + cum_sp, 2)

        tiers_list = list(tier_meta.values())
        if unassigned_row is not None:
            tiers_list.append(unassigned_row)

        # B2B & Walk-in summaries
        cr.execute("""
            WITH valid_paid AS (
                SELECT
                    po.id,
                    po.amount_total,
                    po.partner_id,
                    COALESCE(po.is_refund, FALSE) AS is_refund,
                    COALESCE(rp.is_company, FALSE) AS is_company,
                    COALESCE(rp.pos_total_spent, 0.0) AS pos_total_spent
                FROM pos_order po
                LEFT JOIN res_partner rp ON rp.id = po.partner_id
                WHERE po.state IN ('paid', 'done', 'invoiced')
                  AND po.fnb_branch_id = ANY(%s)
                  AND po.date_order >= %s AND po.date_order < %s
                  AND (po.partner_id IS NULL OR COALESCE(rp.is_internal_user, FALSE) = FALSE)
            ),
            b2b_partners AS (
                SELECT DISTINCT partner_id, pos_total_spent
                FROM valid_paid
                WHERE partner_id IS NOT NULL AND is_company
            )
            SELECT
                (SELECT COUNT(*) FROM b2b_partners) AS b2b_customers,
                COUNT(DISTINCT id) FILTER (WHERE partner_id IS NOT NULL AND is_company AND amount_total > 0 AND NOT is_refund) AS b2b_orders,
                COALESCE(SUM(amount_total) FILTER (WHERE partner_id IS NOT NULL AND is_company), 0.0) AS b2b_rev,
                (SELECT COALESCE(SUM(pos_total_spent), 0.0) FROM b2b_partners) AS b2b_cum,
                COUNT(DISTINCT id) FILTER (WHERE partner_id IS NULL AND amount_total > 0 AND NOT is_refund) AS walkin_orders,
                COALESCE(SUM(amount_total) FILTER (WHERE partner_id IS NULL), 0.0) AS walkin_rev
            FROM valid_paid
        """, (branch_ids, dt_s, dt_e))
        srow = cr.fetchone()
        b2b_summary = {
            'active_customer_count': int(srow[0] or 0),
            'order_count': int(srow[1] or 0),
            'period_revenue': round(float(srow[2] or 0.0), 2),
            'cumulative_spent': round(float(srow[3] or 0.0), 2),
        }
        walkin_summary = {
            'order_count': int(srow[4] or 0),
            'period_revenue': round(float(srow[5] or 0.0), 2),
        }

        # New customers acquired (current & previous)
        branch_cond = "AND fnb_branch_id = ANY(%s)" if scope_mode == 'single_branch' else "AND (fnb_branch_id = ANY(%s) OR fnb_branch_id IS NULL)"
        cr.execute(f"""
            SELECT
                COUNT(*) FILTER (WHERE fnb_join_date BETWEEN %s AND %s) AS cur_new,
                COUNT(*) FILTER (WHERE fnb_join_date BETWEEN %s AND %s) AS prev_new
            FROM res_partner
            WHERE is_fnb_customer = TRUE
              AND active = TRUE
              AND COALESCE(is_internal_user, FALSE) = FALSE
              {branch_cond}
        """, (d_from, d_to, pd_from, pd_to, branch_ids))
        nrow = cr.fetchone()
        new_cur, new_prev = int(nrow[0] or 0), int(nrow[1] or 0)
        new_env = self._build_kpi_envelope(new_cur, new_prev, today, d_from, d_to, ndigits=0)
        new_env['current'] = new_cur
        new_env['previous'] = new_prev

        return {
            'new_customers_acquired': new_env,
            'tiers': tiers_list,
            'b2b_summary': b2b_summary,
            'walkin_summary': walkin_summary,
        }

    def _compute_c02_repeat_and_capture(
        self, branch_ids, dt_s, dt_e, pdt_s, pdt_e, d_from, d_to, today, cur_valid_orders, prev_valid_orders,
    ):
        cr = self.env.cr

        def _snap(s_dt, e_dt, valid_total):
            cr.execute("""
                SELECT
                    COUNT(DISTINCT po.id) AS identified_orders,
                    COUNT(DISTINCT po.partner_id) AS active_identified,
                    COUNT(DISTINCT po.partner_id) FILTER (WHERE COALESCE(rp.pos_order_count, 0) >= 2) AS repeat_customers
                FROM pos_order po
                JOIN res_partner rp ON rp.id = po.partner_id
                WHERE po.state IN ('paid', 'done', 'invoiced')
                  AND po.fnb_branch_id = ANY(%s)
                  AND po.date_order >= %s AND po.date_order < %s
                  AND po.amount_total > 0
                  AND COALESCE(po.is_refund, FALSE) = FALSE
                  AND COALESCE(rp.is_internal_user, FALSE) = FALSE
            """, (branch_ids, s_dt, e_dt))
            r = cr.fetchone()
            id_ord = int(r[0] or 0)
            act_id = int(r[1] or 0)
            rep_c = int(r[2] or 0)
            return {
                'identified_orders': id_ord,
                'active_identified': act_id,
                'repeat_customers': rep_c,
                'repeat_rate_pct': _safe_pct(rep_c, act_id, 2),
                'member_capture_rate_pct': _safe_pct(id_ord, valid_total, 2),
            }

        cur = _snap(dt_s, dt_e, cur_valid_orders)
        prev = _snap(pdt_s, pdt_e, prev_valid_orders)
        return {
            'active_identified_customers': cur['active_identified'],
            'repeat_customers': cur['repeat_customers'],
            'repeat_rate_pct': self._build_kpi_envelope(
                cur['repeat_rate_pct'], prev['repeat_rate_pct'], today, d_from, d_to, ndigits=2,
            ),
            'identified_order_count': cur['identified_orders'],
            'valid_order_count': int(cur_valid_orders),
            'member_capture_rate_pct': self._build_kpi_envelope(
                cur['member_capture_rate_pct'], prev['member_capture_rate_pct'], today, d_from, d_to, ndigits=2,
            ),
        }

    def _compute_c03_revenue_at_risk(
        self, branch_ids, scope_mode, dt_s, dt_e, pdt_s, pdt_e, d_from, d_to, pd_to, today,
    ):
        cr = self.env.cr
        # Lowest active tier has MAX sequence (highest sequence integer = lowest loyalty rank)
        cr.execute("SELECT MAX(sequence) FROM crm_fnb_customer_tier WHERE active = TRUE")
        max_seq_row = cr.fetchone()
        max_tier_seq = max_seq_row[0] if max_seq_row and max_seq_row[0] is not None else None

        rules = self.env['crm.fnb.downgrade.rule'].sudo().search([('active', '=', True)])

        def _get_downgrade_set(ref_date):
            if max_tier_seq is None or not rules:
                return set()
            result = set()
            branch_sql = (
                "AND rp.fnb_branch_id = ANY(%s)"
                if scope_mode == 'single_branch'
                else "AND (rp.fnb_branch_id = ANY(%s) OR rp.fnb_branch_id IS NULL)"
            )
            for rule in rules:
                inactive_m = int(rule.inactive_months or 0)
                warn_d = int(rule.warning_days_before or 0)
                if inactive_m <= 0:
                    continue
                cutoff_start = ref_date - relativedelta(months=inactive_m)
                cutoff_end = cutoff_start + timedelta(days=warn_d)
                cr.execute(f"""
                    SELECT rp.id
                    FROM res_partner rp
                    JOIN crm_fnb_customer_tier ct ON ct.id = rp.fnb_customer_segment AND ct.active = TRUE
                    WHERE rp.is_fnb_customer = TRUE
                      AND rp.active = TRUE
                      AND COALESCE(rp.is_internal_user, FALSE) = FALSE
                      AND ct.sequence < %s
                      AND rp.last_pos_order_date IS NOT NULL
                      AND DATE(rp.last_pos_order_date) >= %s
                      AND DATE(rp.last_pos_order_date) <= %s
                      {branch_sql}
                """, (max_tier_seq, cutoff_start, cutoff_end, branch_ids))
                for row in cr.fetchall():
                    result.add(row[0])
            return result

        def _get_dissatisfied_set(s_dt, e_dt):
            # Tickets ZONE_WARNING / ZONE_CRITICAL or surveys detractor / at_risk without newer purchase order
            cr.execute("""
                WITH neg_events AS (
                    SELECT t.partner_id, t.create_date AS event_dt
                    FROM crm_fnb_ticket t
                    WHERE t.active = TRUE
                      AND t.partner_id IS NOT NULL
                      AND t.branch_id = ANY(%s)
                      AND t.zone_code IN ('ZONE_WARNING', 'ZONE_CRITICAL')
                      AND t.create_date >= %s AND t.create_date < %s
                    UNION ALL
                    SELECT s.partner_id, s.create_date AS event_dt
                    FROM crm_fnb_survey_response s
                    WHERE s.state = 'completed'
                      AND s.partner_id IS NOT NULL
                      AND s.branch_id = ANY(%s)
                      AND (s.nps_category = 'detractor' OR s.risk_level = 'at_risk')
                      AND s.create_date >= %s AND s.create_date < %s
                ),
                latest_neg AS (
                    SELECT partner_id, MAX(event_dt) AS last_event_dt
                    FROM neg_events
                    GROUP BY partner_id
                )
                SELECT ln.partner_id
                FROM latest_neg ln
                JOIN res_partner rp ON rp.id = ln.partner_id
                WHERE rp.active = TRUE
                  AND COALESCE(rp.is_internal_user, FALSE) = FALSE
                  AND NOT EXISTS (
                      SELECT 1
                      FROM pos_order po
                      WHERE po.partner_id = ln.partner_id
                        AND po.state IN ('paid', 'done', 'invoiced')
                        AND po.amount_total > 0
                        AND COALESCE(po.is_refund, FALSE) = FALSE
                        AND po.date_order > ln.last_event_dt
                  )
            """, (branch_ids, s_dt, e_dt, branch_ids, s_dt, e_dt))
            return {r[0] for r in cr.fetchall()}

        def _sum_spent(partner_ids):
            if not partner_ids:
                return 0.0
            cr.execute(
                "SELECT COALESCE(SUM(COALESCE(pos_total_spent, 0.0)), 0.0) FROM res_partner WHERE id = ANY(%s)",
                (list(partner_ids),),
            )
            return float(cr.fetchone()[0] or 0.0)

        cur_down = _get_downgrade_set(today)
        cur_dis = _get_dissatisfied_set(dt_s, dt_e)
        cur_union = cur_down | cur_dis
        cur_overlap = cur_down & cur_dis
        cur_rev = _sum_spent(cur_union)

        prev_down = _get_downgrade_set(pd_to)
        prev_dis = _get_dissatisfied_set(pdt_s, pdt_e)
        prev_rev = _sum_spent(prev_down | prev_dis)

        return {
            'basis': 'pos_total_spent',
            'total_at_risk_revenue': self._build_kpi_envelope(cur_rev, prev_rev, today, d_from, d_to, ndigits=2),
            'total_at_risk_partners': len(cur_union),
            'downgrade_warning_partners': len(cur_down),
            'dissatisfied_unreturned_partners': len(cur_dis),
            'overlap_dedup_count': len(cur_overlap),
        }

    def _compute_c04_care_to_pos(
        self, branch_ids, scope_mode, dt_s, dt_e, pdt_s, pdt_e, d_from, d_to, today, tz_name,
    ):
        cr = self.env.cr
        CareConsole = self.env['crm.fnb.care.console']
        try:
            tz = pytz.timezone(tz_name or 'Asia/Ho_Chi_Minh')
        except Exception:
            tz = pytz.timezone('Asia/Ho_Chi_Minh')

        categories = ('birthday', 'milestone', 'near_promotion', 'downgrade_warning', 'vip_silent_care')
        branch_sql = (
            "AND rp.fnb_branch_id = ANY(%s)"
            if scope_mode == 'single_branch'
            else "AND (rp.fnb_branch_id = ANY(%s) OR rp.fnb_branch_id IS NULL)"
        )

        def _snap(s_dt, e_dt):
            # Take earliest care message per (partner_id, category) within period
            cr.execute(f"""
                SELECT mm.res_id, mm.date, mm.body
                FROM mail_message mm
                JOIN res_partner rp ON rp.id = mm.res_id
                WHERE mm.model = 'res.partner'
                  AND mm.body IS NOT NULL
                  AND mm.date >= %s AND mm.date < %s
                  AND rp.active = TRUE
                  AND COALESCE(rp.is_internal_user, FALSE) = FALSE
                  {branch_sql}
                ORDER BY mm.date ASC, mm.id ASC
            """, (s_dt, e_dt, branch_ids))

            first_care = {}  # (partner_id, cat) -> naive UTC datetime
            for pid, msg_dt, body in cr.fetchall():
                if not body:
                    continue
                body_str = str(body)
                if 'HOÀN TẤT CHĂM SÓC NGẦM TẠI POS' in body_str.upper():
                    cat = 'vip_silent_care'
                else:
                    cat = CareConsole._classify_care_text(body_str)
                if not cat:
                    continue
                key = (pid, cat)
                if key not in first_care:
                    first_care[key] = msg_dt

            by_cat = {c: {'cared': 0, 'returned': 0, 'revenue': 0.0} for c in categories}
            if not first_care:
                return {
                    'cared_partners_count': 0,
                    'returned_partners_count': 0,
                    'conversion_rate_pct': 0.0,
                    'attributed_revenue': 0.0,
                    'by_category': by_cat,
                }

            all_pids = list({pid for pid, _ in first_care.keys()})
            min_care_dt = min(first_care.values())
            max_care_dt = max(first_care.values())
            # Allow orders starting on the same UTC-1d (for UTC+7 same-day VIP silent care) up to +31 days
            cr.execute("""
                SELECT po.id, po.partner_id, po.date_order, po.amount_total
                FROM pos_order po
                WHERE po.partner_id = ANY(%s)
                  AND po.state IN ('paid', 'done', 'invoiced')
                  AND po.amount_total > 0
                  AND COALESCE(po.is_refund, FALSE) = FALSE
                  AND po.date_order >= %s
                  AND po.date_order <= %s
            """, (all_pids, min_care_dt - timedelta(days=1), max_care_dt + timedelta(days=31)))

            orders_by_partner = {}
            for oid, pid, o_dt, amt in cr.fetchall():
                orders_by_partner.setdefault(pid, []).append((oid, o_dt, float(amt or 0.0)))

            cared_partners = set()
            returned_partners = set()
            attributed_orders = {}  # order_id -> amount_total (global dedup across categories)

            def _to_local_date(naive_utc_dt):
                return pytz.utc.localize(naive_utc_dt).astimezone(tz).date()

            for (pid, cat), t_care in first_care.items():
                cared_partners.add(pid)
                by_cat[cat]['cared'] += 1
                cat_matched_orders = []
                care_local_date = _to_local_date(t_care)
                win_end_dt = t_care + timedelta(days=30)
                win_end_date = care_local_date + timedelta(days=30)

                for oid, o_dt, amt in orders_by_partner.get(pid, []):
                    if cat == 'vip_silent_care':
                        o_local_date = _to_local_date(o_dt)
                        matched = (care_local_date <= o_local_date <= win_end_date)
                    else:
                        matched = (t_care < o_dt <= win_end_dt)
                    if matched:
                        cat_matched_orders.append((oid, amt))

                if cat_matched_orders:
                    returned_partners.add(pid)
                    by_cat[cat]['returned'] += 1
                    cat_rev = 0.0
                    for oid, amt in cat_matched_orders:
                        cat_rev += amt
                        attributed_orders[oid] = amt
                    by_cat[cat]['revenue'] = round(by_cat[cat]['revenue'] + cat_rev, 2)

            cared_cnt = len(cared_partners)
            ret_cnt = len(returned_partners)
            total_rev = round(sum(attributed_orders.values()), 2)
            return {
                'cared_partners_count': cared_cnt,
                'returned_partners_count': ret_cnt,
                'conversion_rate_pct': _safe_pct(ret_cnt, cared_cnt, 2),
                'attributed_revenue': total_rev,
                'by_category': by_cat,
            }

        cur = _snap(dt_s, dt_e)
        prev = _snap(pdt_s, pdt_e)
        return {
            'window_days': 30,
            'cared_partners_count': cur['cared_partners_count'],
            'returned_partners_count': cur['returned_partners_count'],
            'conversion_rate_pct': self._build_kpi_envelope(
                cur['conversion_rate_pct'], prev['conversion_rate_pct'], today, d_from, d_to, ndigits=2,
            ),
            'attributed_revenue': self._build_kpi_envelope(
                cur['attributed_revenue'], prev['attributed_revenue'], today, d_from, d_to, ndigits=2,
            ),
            'by_category': cur['by_category'],
        }

    # =========================================================================
    # Pillar 3: CX & Closed-Loop Recovery (X01-X04)
    # =========================================================================
    def _compute_pillar_3_snapshot(self, branch_ids, dt_s, dt_e, window_days):
        cr = self.env.cr

        # X01 CSAT & X02 NPS (matches kpi_target.py: create_date, branch_id, state='completed')
        cr.execute("""
            SELECT
                COUNT(*) AS completed_cnt,
                AVG(csat_score_int) FILTER (WHERE csat_score_int BETWEEN 1 AND 5) AS csat_avg,
                COUNT(*) FILTER (WHERE nps_score IS NOT NULL) AS nps_cnt,
                COUNT(*) FILTER (WHERE nps_score >= 9) AS promoters,
                COUNT(*) FILTER (WHERE nps_score IN (7, 8)) AS passives,
                COUNT(*) FILTER (WHERE nps_score <= 6) AS detractors
            FROM crm_fnb_survey_response
            WHERE state = 'completed'
              AND branch_id = ANY(%s)
              AND create_date >= %s AND create_date < %s
        """, (branch_ids, dt_s, dt_e))
        srow = cr.fetchone()
        completed_cnt = int(srow[0] or 0)
        csat_avg = round(float(srow[1]), 2) if srow[1] is not None else 0.0
        nps_cnt = int(srow[2] or 0)
        promoters = int(srow[3] or 0)
        passives = int(srow[4] or 0)
        detractors = int(srow[5] or 0)
        nps = round(((promoters - detractors) / nps_cnt) * 100.0, 1) if nps_cnt > 0 else 0.0

        # X03 SLA Compliance, MTTR & MTTA (matches kpi_target.py: close_date)
        cr.execute("""
            SELECT
                COUNT(*) AS total_closed,
                COUNT(*) FILTER (WHERE sla_deadline IS NULL OR close_date <= sla_deadline) AS on_time,
                AVG(EXTRACT(EPOCH FROM (close_date - create_date)) / 3600.0) AS mttr_hrs,
                AVG(mtta_minutes) FILTER (WHERE mtta_minutes IS NOT NULL) AS mtta_mins
            FROM crm_fnb_ticket
            WHERE close_date IS NOT NULL
              AND branch_id = ANY(%s)
              AND close_date >= %s AND close_date < %s
        """, (branch_ids, dt_s, dt_e))
        trow = cr.fetchone()
        sla_total = int(trow[0] or 0)
        sla_on_time = int(trow[1] or 0)
        sla_pct = _safe_pct(sla_on_time, sla_total, 1)
        mttr_hours = round(float(trow[2]), 1) if trow[2] is not None else 0.0
        mtta_mins = round(float(trow[3]), 1) if trow[3] is not None else 0.0

        # X04 Recovery Rate % (matches kpi_target.py: write_date)
        cr.execute("""
            SELECT
                COUNT(*) AS total_rec,
                COUNT(*) FILTER (WHERE callback_status = 'recovered') AS recovered_cnt,
                COUNT(*) FILTER (WHERE callback_status = 'failed') AS failed_cnt,
                COUNT(*) FILTER (WHERE callback_status = 'unreachable') AS unreachable_cnt
            FROM crm_fnb_ticket
            WHERE is_recovery_needed = TRUE
              AND callback_status IN ('recovered', 'failed', 'unreachable')
              AND branch_id = ANY(%s)
              AND write_date >= %s AND write_date < %s
        """, (branch_ids, dt_s, dt_e))
        rrow = cr.fetchone()
        rec_total = int(rrow[0] or 0)
        rec_ok = int(rrow[1] or 0)
        rec_fail = int(rrow[2] or 0)
        rec_unreach = int(rrow[3] or 0)
        rec_pct = _safe_pct(rec_ok, rec_total, 1)

        # X04 Recovered Revenue (30d / 60d, strict multi-ticket dedup via EXISTS)
        cr.execute("""
            SELECT
                COUNT(DISTINCT po.partner_id) AS recovered_partners_count,
                COUNT(DISTINCT po.id) AS recovered_order_count,
                COALESCE(SUM(po.amount_total), 0.0) AS recovered_revenue
            FROM pos_order po
            LEFT JOIN res_partner rp ON rp.id = po.partner_id
            WHERE po.state IN ('paid', 'done', 'invoiced')
              AND po.amount_total > 0
              AND COALESCE(po.is_refund, FALSE) = FALSE
              AND po.partner_id IS NOT NULL
              AND COALESCE(rp.is_internal_user, FALSE) = FALSE
              AND EXISTS (
                  SELECT 1
                  FROM crm_fnb_ticket t
                  WHERE t.partner_id = po.partner_id
                    AND t.active = TRUE
                    AND t.is_recovery_needed = TRUE
                    AND t.callback_status = 'recovered'
                    AND t.branch_id = ANY(%s)
                    AND COALESCE(t.close_date, t.write_date) >= %s
                    AND COALESCE(t.close_date, t.write_date) < %s
                    AND po.date_order > COALESCE(t.close_date, t.write_date)
                    AND po.date_order <= COALESCE(t.close_date, t.write_date) + (%s * INTERVAL '1 day')
              )
        """, (branch_ids, dt_s, dt_e, int(window_days)))
        rrrow = cr.fetchone()
        rec_partners = int(rrrow[0] or 0)
        rec_orders = int(rrrow[1] or 0)
        rec_revenue = round(float(rrrow[2] or 0.0), 2)

        # DS-CCRE 2D Zones for active tickets created in period
        zones = {
            'ZONE_SAFE': 0,
            'ZONE_NEUTRAL': 0,
            'ZONE_WARNING': 0,
            'ZONE_CRITICAL': 0,
        }
        cr.execute("""
            SELECT zone_code, COUNT(*)
            FROM crm_fnb_ticket
            WHERE active = TRUE
              AND branch_id = ANY(%s)
              AND create_date >= %s AND create_date < %s
              AND zone_code IS NOT NULL
            GROUP BY zone_code
        """, (branch_ids, dt_s, dt_e))
        for zcode, zcnt in cr.fetchall():
            if zcode in zones:
                zones[zcode] = int(zcnt or 0)

        return {
            'completed_survey_count': completed_cnt,
            'csat_avg': csat_avg,
            'nps_sample_count': nps_cnt,
            'promoters_count': promoters,
            'passives_count': passives,
            'detractors_count': detractors,
            'nps': nps,
            'sla_closed_total': sla_total,
            'sla_on_time_count': sla_on_time,
            'sla_compliance_pct': sla_pct,
            'mttr_hours': mttr_hours,
            'mtta_minutes_avg': mtta_mins,
            'recovery_needed_closed': rec_total,
            'recovered_ticket_count': rec_ok,
            'failed_ticket_count': rec_fail,
            'unreachable_ticket_count': rec_unreach,
            'recovery_rate_pct': rec_pct,
            'recovered_partners_count': rec_partners,
            'recovered_order_count': rec_orders,
            'recovered_revenue': rec_revenue,
            'zones': zones,
        }

    # =========================================================================
    # Pillar 4: Governance, Dual-Score Matrix, Pareto & Channels LTV
    # =========================================================================
    def _compute_g01_exceptions(self, branch_ids, scope_mode, closed_stage_ids, dt_s, dt_e):
        cr = self.env.cr
        # Real-time open ticket exceptions (using stage_id.is_closed, NOT non-stored stage_code)
        cr.execute("""
            SELECT
                COUNT(*) FILTER (WHERE t.is_escalated_to_om = TRUE AND NOT (t.stage_id = ANY(%s))) AS escalated_open,
                COUNT(*) FILTER (WHERE t.sla_status = 'late' AND NOT (t.stage_id = ANY(%s))) AS sla_late_open,
                COUNT(*) FILTER (WHERE t.callback_status = 'pending') AS callback_pending
            FROM crm_fnb_ticket t
            WHERE t.active = TRUE
              AND t.branch_id = ANY(%s)
        """, (closed_stage_ids, closed_stage_ids, branch_ids))
        erow = cr.fetchone()
        escalated_open = int(erow[0] or 0)
        sla_late_open = int(erow[1] or 0)
        callback_pending = int(erow[2] or 0)

        branch_sql = (
            "AND fnb_branch_id = ANY(%s)"
            if scope_mode == 'single_branch'
            else "AND (fnb_branch_id = ANY(%s) OR fnb_branch_id IS NULL)"
        )
        cr.execute(f"""
            SELECT COUNT(*)
            FROM res_partner
            WHERE active = TRUE
              AND fnb_vip_silent_care = TRUE
              AND COALESCE(is_internal_user, FALSE) = FALSE
              {branch_sql}
        """, (branch_ids,))
        vip_silent_cnt = int(cr.fetchone()[0] or 0)

        cr.execute("""
            SELECT
                COUNT(*) FILTER (WHERE state = 'submitted') AS submitted_now,
                COUNT(*) FILTER (WHERE create_date >= %s AND create_date < %s) AS created_in_period
            FROM crm_fnb_archive_request
            WHERE branch_id = ANY(%s)
        """, (dt_s, dt_e, branch_ids))
        arow = cr.fetchone()
        archive_submitted = int(arow[0] or 0)
        archive_in_period = int(arow[1] or 0)

        cr.execute("""
            SELECT COUNT(*)
            FROM crm_fnb_ticket
            WHERE branch_id = ANY(%s)
              AND create_date >= %s AND create_date < %s
        """, (branch_ids, dt_s, dt_e))
        tickets_created = int(cr.fetchone()[0] or 0)

        return {
            'is_realtime': True,
            'escalated_to_om_open_count': escalated_open,
            'sla_late_open_count': sla_late_open,
            'callback_pending_count': callback_pending,
            'vip_silent_care_active_count': vip_silent_cnt,
            'archive_request_submitted_count': archive_submitted,
            'archive_requests_in_period': archive_in_period,
            'tickets_created_in_period': tickets_created,
            'archive_request_ratio_pct': _safe_pct(archive_in_period, tickets_created, 2),
        }

    def _compute_g02_branch_dual_score(self, all_branches, dt_s, dt_e, d_from, d_to, resolved_or_closed_ids):
        branch_ids = all_branches.ids
        if not branch_ids:
            return {
                'matrix_visible': True,
                'threshold': self._DUAL_SCORE_THRESHOLD,
                'weights': {'business': self._BUSINESS_WEIGHTS, 'cx': self._CX_WEIGHTS},
                'branches': [],
            }

        cr = self.env.cr
        # Batched POS stats per branch
        cr.execute("""
            WITH valid_paid AS (
                SELECT
                    po.id,
                    po.fnb_branch_id AS branch_id,
                    po.amount_total,
                    po.partner_id,
                    COALESCE(po.is_refund, FALSE) AS is_refund,
                    COALESCE(rp.pos_order_count, 0) AS partner_order_count
                FROM pos_order po
                LEFT JOIN res_partner rp ON rp.id = po.partner_id
                WHERE po.state IN ('paid', 'done', 'invoiced')
                  AND po.fnb_branch_id = ANY(%s)
                  AND po.date_order >= %s AND po.date_order < %s
                  AND (po.partner_id IS NULL OR COALESCE(rp.is_internal_user, FALSE) = FALSE)
            )
            SELECT
                branch_id,
                COALESCE(SUM(amount_total), 0.0) AS net_revenue,
                COALESCE(SUM(amount_total) FILTER (WHERE amount_total > 0 AND NOT is_refund), 0.0) AS gross_revenue,
                COUNT(*) FILTER (WHERE amount_total > 0 AND NOT is_refund) AS valid_orders,
                COALESCE(ABS(SUM(amount_total) FILTER (WHERE amount_total < 0 OR is_refund)), 0.0) AS refund_amount,
                COUNT(DISTINCT partner_id) FILTER (WHERE partner_id IS NOT NULL AND amount_total > 0 AND NOT is_refund) AS active_id_cust,
                COUNT(DISTINCT partner_id) FILTER (WHERE partner_id IS NOT NULL AND amount_total > 0 AND NOT is_refund AND partner_order_count >= 2) AS repeat_cust
            FROM valid_paid
            GROUP BY branch_id
        """, (branch_ids, dt_s, dt_e))
        pos_map = {r[0]: r for r in cr.fetchall()}

        # Batched Gross Margin per branch (Gap #3)
        cr.execute("""
            SELECT
                po.fnb_branch_id AS branch_id,
                COALESCE(SUM(COALESCE(pol.price_subtotal, 0.0)), 0.0) AS subtotal,
                COALESCE(SUM(COALESCE(pol.total_cost, 0.0)), 0.0) AS cost
            FROM pos_order_line pol
            JOIN pos_order po ON po.id = pol.order_id
            LEFT JOIN res_partner rp ON rp.id = po.partner_id
            WHERE po.state IN ('paid', 'done', 'invoiced')
              AND po.fnb_branch_id = ANY(%s)
              AND po.date_order >= %s AND po.date_order < %s
              AND (po.partner_id IS NULL OR COALESCE(rp.is_internal_user, FALSE) = FALSE)
            GROUP BY po.fnb_branch_id
        """, (branch_ids, dt_s, dt_e))
        margin_map = {}
        for bid, sub, cost in cr.fetchall():
            sub_f, cost_f = float(sub or 0.0), float(cost or 0.0)
            margin_map[bid] = _safe_pct(sub_f - cost_f, sub_f, 2) if (cost_f > 0.0 and sub_f != 0.0) else None

        # Batched incident orders per branch
        cr.execute("""
            WITH valid_purchase AS (
                SELECT po.id, po.fnb_branch_id AS branch_id, po.fnb_ticket_id
                FROM pos_order po
                LEFT JOIN res_partner rp ON rp.id = po.partner_id
                WHERE po.state IN ('paid', 'done', 'invoiced')
                  AND po.fnb_branch_id = ANY(%s)
                  AND po.date_order >= %s AND po.date_order < %s
                  AND (po.partner_id IS NULL OR COALESCE(rp.is_internal_user, FALSE) = FALSE)
                  AND po.amount_total > 0
                  AND COALESCE(po.is_refund, FALSE) = FALSE
            ),
            links AS (
                SELECT vp.branch_id, vp.id AS order_id
                FROM valid_purchase vp
                JOIN crm_fnb_ticket t ON t.id = vp.fnb_ticket_id AND t.active = TRUE
                UNION
                SELECT vp.branch_id, vp.id AS order_id
                FROM valid_purchase vp
                JOIN crm_fnb_ticket t ON t.pos_order_id = vp.id AND t.active = TRUE
            )
            SELECT branch_id, COUNT(DISTINCT order_id)
            FROM links
            GROUP BY branch_id
        """, (branch_ids, dt_s, dt_e))
        inc_map = {r[0]: int(r[1] or 0) for r in cr.fetchall()}

        # Batched CSAT & NPS per branch
        cr.execute("""
            SELECT
                branch_id,
                AVG(csat_score_int) FILTER (WHERE csat_score_int BETWEEN 1 AND 5) AS csat_avg,
                COUNT(*) FILTER (WHERE nps_score IS NOT NULL) AS nps_cnt,
                COUNT(*) FILTER (WHERE nps_score >= 9) AS promoters,
                COUNT(*) FILTER (WHERE nps_score <= 6) AS detractors
            FROM crm_fnb_survey_response
            WHERE state = 'completed'
              AND branch_id = ANY(%s)
              AND create_date >= %s AND create_date < %s
            GROUP BY branch_id
        """, (branch_ids, dt_s, dt_e))
        survey_map = {r[0]: r for r in cr.fetchall()}

        # Batched SLA per branch
        cr.execute("""
            SELECT
                branch_id,
                COUNT(*) AS total_closed,
                COUNT(*) FILTER (WHERE sla_deadline IS NULL OR close_date <= sla_deadline) AS on_time
            FROM crm_fnb_ticket
            WHERE close_date IS NOT NULL
              AND branch_id = ANY(%s)
              AND close_date >= %s AND close_date < %s
            GROUP BY branch_id
        """, (branch_ids, dt_s, dt_e))
        sla_map = {r[0]: r for r in cr.fetchall()}

        # Batched Recovery per branch
        cr.execute("""
            SELECT
                branch_id,
                COUNT(*) AS total_rec,
                COUNT(*) FILTER (WHERE callback_status = 'recovered') AS rec_ok
            FROM crm_fnb_ticket
            WHERE is_recovery_needed = TRUE
              AND callback_status IN ('recovered', 'failed', 'unreachable')
              AND branch_id = ANY(%s)
              AND write_date >= %s AND write_date < %s
            GROUP BY branch_id
        """, (branch_ids, dt_s, dt_e))
        rec_map = {r[0]: r for r in cr.fetchall()}

        # Targets per branch (net_revenue & aov)
        target_recs = self.env['crm.fnb.kpi.target'].sudo().search([
            ('kpi_metric', 'in', ('net_revenue', 'aov')),
            ('branch_id', 'in', branch_ids),
            ('date_from', '<=', d_to),
            ('date_to', '>=', d_from),
        ], order='date_from desc, id desc')
        target_map = {}
        for tr in target_recs:
            key = (tr.branch_id.id, tr.kpi_metric)
            if key not in target_map:
                target_map[key] = float(tr.target_value or 0.0)

        # Compute raw branch stats first for chain_max_fallback
        raw_stats = []
        for br in all_branches:
            bid = br.id
            pr = pos_map.get(bid)
            net_rev = float(pr[1] or 0.0) if pr else 0.0
            gross_rev = float(pr[2] or 0.0) if pr else 0.0
            valid_ord = int(pr[3] or 0) if pr else 0
            ref_amt = float(pr[4] or 0.0) if pr else 0.0
            act_id = int(pr[5] or 0) if pr else 0
            rep_c = int(pr[6] or 0) if pr else 0
            aov = round(net_rev / valid_ord, 2) if valid_ord > 0 else 0.0
            repeat_pct = _safe_pct(rep_c, act_id, 2)
            refund_pct = _safe_pct(ref_amt, gross_rev, 2)
            inc_cnt = inc_map.get(bid, 0)
            inc_pct = _safe_pct(inc_cnt, valid_ord, 2)

            sr = survey_map.get(bid)
            csat_avg = round(float(sr[1]), 2) if (sr and sr[1] is not None) else 0.0
            nps_cnt = int(sr[2] or 0) if sr else 0
            prom = int(sr[3] or 0) if sr else 0
            det = int(sr[4] or 0) if sr else 0
            nps = round(((prom - det) / nps_cnt) * 100.0, 1) if nps_cnt > 0 else 0.0

            slr = sla_map.get(bid)
            sla_pct = _safe_pct(int(slr[2] or 0), int(slr[1] or 0), 1) if slr else 0.0

            rcr = rec_map.get(bid)
            rec_pct = _safe_pct(int(rcr[2] or 0), int(rcr[1] or 0), 1) if rcr else 0.0

            raw_stats.append({
                'branch': br,
                'net_revenue': net_rev,
                'aov': aov,
                'repeat_rate_pct': repeat_pct,
                'refund_rate_pct': refund_pct,
                'incident_order_rate_pct': inc_pct,
                'margin_pct': margin_map.get(bid),
                'csat_avg': csat_avg,
                'sla_compliance_pct': sla_pct,
                'recovery_rate_pct': rec_pct,
                'nps': nps,
            })

        max_net_rev = max((s['net_revenue'] for s in raw_stats), default=0.0)
        max_aov = max((s['aov'] for s in raw_stats), default=0.0)
        threshold = self._DUAL_SCORE_THRESHOLD

        branches_out = []
        for s in raw_stats:
            bid = s['branch'].id
            rev_t = target_map.get((bid, 'net_revenue'))
            aov_t = target_map.get((bid, 'aov'))

            rev_ach = _safe_pct(s['net_revenue'], rev_t, 1) if (rev_t and rev_t > 0) else None
            aov_ach = _safe_pct(s['aov'], aov_t, 1) if (aov_t and aov_t > 0) else None
            target_missing = (rev_ach is None or aov_ach is None)
            norm_mode = 'chain_max_fallback' if target_missing else 'kpi_target'

            rev_score = _clamp(rev_ach) if rev_ach is not None else (_clamp(_safe_pct(s['net_revenue'], max_net_rev, 1)) if max_net_rev > 0 else 0.0)
            aov_score = _clamp(aov_ach) if aov_ach is not None else (_clamp(_safe_pct(s['aov'], max_aov, 1)) if max_aov > 0 else 0.0)
            repeat_score = _clamp(s['repeat_rate_pct'])
            leakage_score = _clamp(100.0 - s['refund_rate_pct'] - s['incident_order_rate_pct'])

            business_score = round(
                self._BUSINESS_WEIGHTS['net_revenue_kpi'] * rev_score
                + self._BUSINESS_WEIGHTS['aov_kpi'] * aov_score
                + self._BUSINESS_WEIGHTS['repeat_rate'] * repeat_score
                + self._BUSINESS_WEIGHTS['leakage_control'] * leakage_score,
                1,
            )

            csat_norm = _clamp((s['csat_avg'] / 5.0) * 100.0)
            sla_norm = _clamp(s['sla_compliance_pct'])
            rec_norm = _clamp(s['recovery_rate_pct'])
            nps_norm = _clamp((s['nps'] + 100.0) / 2.0)

            cx_score = round(
                self._CX_WEIGHTS['csat'] * csat_norm
                + self._CX_WEIGHTS['sla_compliance'] * sla_norm
                + self._CX_WEIGHTS['recovery_rate'] * rec_norm
                + self._CX_WEIGHTS['nps'] * nps_norm,
                1,
            )

            if business_score >= threshold and cx_score >= threshold:
                quadrant = 'star'
            elif business_score >= threshold and cx_score < threshold:
                quadrant = 'brand_burn'
            elif business_score < threshold and cx_score >= threshold:
                quadrant = 'low_traffic'
            else:
                quadrant = 'red_alert'

            branches_out.append({
                'branch_id': bid,
                'branch_code': s['branch'].code or '',
                'branch_name': s['branch'].name or '',
                'business_score': business_score,
                'cx_score': cx_score,
                'quadrant': quadrant,
                'target_missing': target_missing,
                'normalization_mode': norm_mode,
                'components': {
                    'net_revenue': round(s['net_revenue'], 2),
                    'net_revenue_ach_pct': rev_ach,
                    'aov': round(s['aov'], 2),
                    'aov_ach_pct': aov_ach,
                    'repeat_rate_pct': s['repeat_rate_pct'],
                    'refund_rate_pct': s['refund_rate_pct'],
                    'incident_order_rate_pct': s['incident_order_rate_pct'],
                    'leakage_control_score': round(leakage_score, 2),
                    'margin_pct': s['margin_pct'],
                    'csat_avg': s['csat_avg'],
                    'sla_compliance_pct': s['sla_compliance_pct'],
                    'recovery_rate_pct': s['recovery_rate_pct'],
                    'nps': s['nps'],
                },
            })

        return {
            'matrix_visible': True,
            'threshold': threshold,
            'weights': {
                'business': dict(self._BUSINESS_WEIGHTS),
                'cx': dict(self._CX_WEIGHTS),
            },
            'branches': branches_out,
        }

    def _compute_g03_pareto_incidents(self, branch_ids, dt_s, dt_e, lang):
        cr = self.env.cr
        # Aggregate per ticket_type_id with recovery_rate_pct (Gap #2a)
        cr.execute("""
            WITH period_tickets AS (
                SELECT
                    t.id,
                    t.ticket_type_id,
                    t.branch_id,
                    t.pos_order_id,
                    t.is_recovery_needed,
                    t.callback_status
                FROM crm_fnb_ticket t
                WHERE t.active = TRUE
                  AND t.branch_id = ANY(%s)
                  AND t.create_date >= %s AND t.create_date < %s
            ),
            ticket_orders AS (
                SELECT pt.id AS ticket_id, po.id AS order_id, po.amount_total
                FROM period_tickets pt
                JOIN pos_order po ON po.id = pt.pos_order_id
                WHERE po.amount_total > 0 AND COALESCE(po.is_refund, FALSE) = FALSE
                UNION
                SELECT pt.id AS ticket_id, po.id AS order_id, po.amount_total
                FROM period_tickets pt
                JOIN pos_order po ON po.fnb_ticket_id = pt.id
                WHERE po.amount_total > 0 AND COALESCE(po.is_refund, FALSE) = FALSE
            ),
            type_orders AS (
                SELECT DISTINCT pt.ticket_type_id, to_ord.order_id, to_ord.amount_total
                FROM period_tickets pt
                JOIN ticket_orders to_ord ON to_ord.ticket_id = pt.id
            ),
            type_rev AS (
                SELECT
                    ticket_type_id,
                    COUNT(order_id) AS linked_order_count,
                    COALESCE(SUM(amount_total), 0.0) AS impacted_revenue
                FROM type_orders
                GROUP BY ticket_type_id
            ),
            type_stats AS (
                SELECT
                    ticket_type_id,
                    COUNT(*) AS ticket_count,
                    COUNT(*) FILTER (WHERE is_recovery_needed = TRUE AND callback_status IN ('recovered', 'failed', 'unreachable')) AS rec_total,
                    COUNT(*) FILTER (WHERE is_recovery_needed = TRUE AND callback_status = 'recovered') AS rec_ok
                FROM period_tickets
                GROUP BY ticket_type_id
            )
            SELECT
                ts.ticket_type_id,
                tt.code,
                tt.name,
                ts.ticket_count,
                COALESCE(tr.linked_order_count, 0) AS linked_order_count,
                COALESCE(tr.impacted_revenue, 0.0) AS impacted_revenue,
                ts.rec_total,
                ts.rec_ok
            FROM type_stats ts
            LEFT JOIN type_rev tr ON tr.ticket_type_id IS NOT DISTINCT FROM ts.ticket_type_id
            LEFT JOIN crm_fnb_ticket_type tt ON tt.id = ts.ticket_type_id
            ORDER BY COALESCE(tr.impacted_revenue, 0.0) DESC, ts.ticket_count DESC
        """, (branch_ids, dt_s, dt_e))
        rows = cr.fetchall()

        # Per (ticket_type_id, branch_id) breakdown for Treemap Spatial Zoom (Gap #2b)
        cr.execute("""
            WITH period_tickets AS (
                SELECT
                    t.id,
                    t.ticket_type_id,
                    t.branch_id,
                    t.pos_order_id,
                    t.is_recovery_needed,
                    t.callback_status
                FROM crm_fnb_ticket t
                WHERE t.active = TRUE
                  AND t.branch_id = ANY(%s)
                  AND t.create_date >= %s AND t.create_date < %s
            ),
            ticket_orders AS (
                SELECT pt.id AS ticket_id, po.id AS order_id, po.amount_total
                FROM period_tickets pt
                JOIN pos_order po ON po.id = pt.pos_order_id
                WHERE po.amount_total > 0 AND COALESCE(po.is_refund, FALSE) = FALSE
                UNION
                SELECT pt.id AS ticket_id, po.id AS order_id, po.amount_total
                FROM period_tickets pt
                JOIN pos_order po ON po.fnb_ticket_id = pt.id
                WHERE po.amount_total > 0 AND COALESCE(po.is_refund, FALSE) = FALSE
            ),
            tb_orders AS (
                SELECT DISTINCT pt.ticket_type_id, pt.branch_id, to_ord.order_id, to_ord.amount_total
                FROM period_tickets pt
                JOIN ticket_orders to_ord ON to_ord.ticket_id = pt.id
            ),
            tb_rev AS (
                SELECT ticket_type_id, branch_id, COALESCE(SUM(amount_total), 0.0) AS impacted_revenue
                FROM tb_orders
                GROUP BY ticket_type_id, branch_id
            ),
            tb_stats AS (
                SELECT
                    ticket_type_id,
                    branch_id,
                    COUNT(*) AS ticket_count,
                    COUNT(*) FILTER (WHERE is_recovery_needed = TRUE AND callback_status IN ('recovered', 'failed', 'unreachable')) AS rec_total,
                    COUNT(*) FILTER (WHERE is_recovery_needed = TRUE AND callback_status = 'recovered') AS rec_ok
                FROM period_tickets
                GROUP BY ticket_type_id, branch_id
            )
            SELECT
                tbs.ticket_type_id,
                tbs.branch_id,
                b.code,
                b.name,
                tbs.ticket_count,
                COALESCE(tbr.impacted_revenue, 0.0) AS impacted_revenue,
                tbs.rec_total,
                tbs.rec_ok
            FROM tb_stats tbs
            LEFT JOIN tb_rev tbr
              ON tbr.ticket_type_id IS NOT DISTINCT FROM tbs.ticket_type_id
             AND tbr.branch_id IS NOT DISTINCT FROM tbs.branch_id
            LEFT JOIN fnb_branch b ON b.id = tbs.branch_id
            ORDER BY COALESCE(tbr.impacted_revenue, 0.0) DESC, tbs.ticket_count DESC
        """, (branch_ids, dt_s, dt_e))
        by_branch_map = {}
        for r in cr.fetchall():
            tid, bid, bcode, bname, tcnt, imp_rev, rec_tot, rec_ok = r
            rec_rate = _safe_pct(rec_ok, rec_tot, 1) if rec_tot else None
            by_branch_map.setdefault(tid, []).append({
                'branch_id': bid,
                'branch_code': bcode or '',
                'branch_name': bname or 'Chưa gán chi nhánh',
                'ticket_count': int(tcnt or 0),
                'impacted_revenue': round(float(imp_rev or 0.0), 2),
                'recovery_rate_pct': rec_rate,
            })

        total_tickets = sum(int(r[3] or 0) for r in rows)
        total_impacted_rev = round(sum(float(r[5] or 0.0) for r in rows), 2)

        items = []
        cum_rev_pct = 0.0
        cum_cnt_pct = 0.0
        for r in rows:
            tid, tcode, tname_raw, tcnt, ord_cnt, imp_rev, rec_tot, rec_ok = r
            tcnt = int(tcnt or 0)
            imp_rev = round(float(imp_rev or 0.0), 2)
            share_rev = _safe_pct(imp_rev, total_impacted_rev, 2)
            share_cnt = _safe_pct(tcnt, total_tickets, 2)
            cum_rev_pct = round(min(100.0, cum_rev_pct + share_rev), 2)
            cum_cnt_pct = round(min(100.0, cum_cnt_pct + share_cnt), 2)
            rec_rate = _safe_pct(rec_ok, rec_tot, 1) if rec_tot else None
            items.append({
                'ticket_type_id': tid,
                'ticket_type_code': tcode or 'uncategorized',
                'ticket_type_name': self._extract_translated(tname_raw, lang) if tid else 'Chưa phân loại',
                'ticket_count': tcnt,
                'linked_order_count': int(ord_cnt or 0),
                'impacted_revenue': imp_rev,
                'share_by_count_pct': share_cnt,
                'share_by_revenue_pct': share_rev,
                'cumulative_revenue_pct': cum_rev_pct,
                'cumulative_count_pct': cum_cnt_pct,
                'recovery_rate_pct': rec_rate,
                'by_branch': by_branch_map.get(tid, []),
            })

        return {
            'total_tickets': total_tickets,
            'total_impacted_revenue': total_impacted_rev,
            'items': items,
        }

    def _compute_g04_channels_ltv(self, branch_ids, scope_mode, dt_s, dt_e, d_from, d_to):
        cr = self.env.cr
        branch_sql = (
            "AND fnb_branch_id = ANY(%s)"
            if scope_mode == 'single_branch'
            else "AND (fnb_branch_id = ANY(%s) OR fnb_branch_id IS NULL)"
        )
        cr.execute(f"""
            SELECT
                COALESCE(fnb_acquisition_source, 'manual') AS source,
                COUNT(*) AS new_customers,
                COUNT(*) FILTER (WHERE COALESCE(pos_order_count, 0) >= 2) AS repeat_customers,
                COALESCE(AVG(COALESCE(pos_total_spent, 0.0)), 0.0) AS avg_ltv,
                COALESCE(SUM(COALESCE(pos_total_spent, 0.0)), 0.0) AS total_ltv
            FROM res_partner
            WHERE is_fnb_customer = TRUE
              AND active = TRUE
              AND COALESCE(is_internal_user, FALSE) = FALSE
              AND fnb_join_date BETWEEN %s AND %s
              {branch_sql}
            GROUP BY COALESCE(fnb_acquisition_source, 'manual')
            ORDER BY total_ltv DESC, new_customers DESC
        """, (d_from, d_to, branch_ids))
        acquisition_channels = []
        for src, new_c, rep_c, avg_ltv, tot_ltv in cr.fetchall():
            new_c = int(new_c or 0)
            rep_c = int(rep_c or 0)
            acquisition_channels.append({
                'source': src,
                'new_customers': new_c,
                'repeat_customers': rep_c,
                'repeat_rate_pct': _safe_pct(rep_c, new_c, 2),
                'avg_ltv': round(float(avg_ltv or 0.0), 2),
                'total_ltv': round(float(tot_ltv or 0.0), 2),
            })

        cr.execute("""
            SELECT
                COALESCE(source, 'other') AS source,
                COUNT(*) AS completed_count,
                AVG(csat_score_int) FILTER (WHERE csat_score_int BETWEEN 1 AND 5) AS csat_avg,
                COUNT(*) FILTER (WHERE nps_score IS NOT NULL) AS nps_cnt,
                COUNT(*) FILTER (WHERE nps_score >= 9) AS promoters,
                COUNT(*) FILTER (WHERE nps_score <= 6) AS detractors
            FROM crm_fnb_survey_response
            WHERE state = 'completed'
              AND branch_id = ANY(%s)
              AND create_date >= %s AND create_date < %s
            GROUP BY COALESCE(source, 'other')
            ORDER BY completed_count DESC
        """, (branch_ids, dt_s, dt_e))
        srows = cr.fetchall()
        total_surveys = sum(int(r[1] or 0) for r in srows)
        survey_channels = []
        for src, cnt, csat_avg, nps_cnt, prom, det in srows:
            cnt = int(cnt or 0)
            nps_cnt = int(nps_cnt or 0)
            nps_val = round(((int(prom or 0) - int(det or 0)) / nps_cnt) * 100.0, 1) if nps_cnt > 0 else 0.0
            survey_channels.append({
                'source': src,
                'completed_count': cnt,
                'share_pct': _safe_pct(cnt, total_surveys, 2),
                'csat_avg': round(float(csat_avg), 2) if csat_avg is not None else 0.0,
                'nps': nps_val,
            })

        return {
            'acquisition_channels': acquisition_channels,
            'survey_channels': survey_channels,
        }

    # =========================================================================
    # Additive UI Extension (Gap #1): 14-day Daily Sparkline Series
    # =========================================================================
    def _compute_daily_series_14d(self, branch_ids, d_to, tz_name):
        series_start = d_to - timedelta(days=13)
        dt_s, dt_e = self._local_dates_to_utc_range(series_start, d_to, tz_name)
        cr = self.env.cr
        cr.execute("""
            SELECT
                (po.date_order AT TIME ZONE 'UTC' AT TIME ZONE %s)::date AS local_day,
                COALESCE(SUM(po.amount_total), 0.0) AS net_revenue,
                COUNT(*) FILTER (WHERE po.amount_total > 0 AND COALESCE(po.is_refund, FALSE) = FALSE) AS valid_orders
            FROM pos_order po
            LEFT JOIN res_partner rp ON rp.id = po.partner_id
            WHERE po.state IN ('paid', 'done', 'invoiced')
              AND po.fnb_branch_id = ANY(%s)
              AND po.date_order >= %s AND po.date_order < %s
              AND (po.partner_id IS NULL OR COALESCE(rp.is_internal_user, FALSE) = FALSE)
            GROUP BY local_day
            ORDER BY local_day ASC
        """, (tz_name or 'Asia/Ho_Chi_Minh', branch_ids, dt_s, dt_e))
        day_map = {}
        for lday, net_rev, valid_ord in cr.fetchall():
            net_rev_f = float(net_rev or 0.0)
            ord_i = int(valid_ord or 0)
            day_map[lday] = {
                'net_revenue': round(net_rev_f, 2),
                'aov': round(net_rev_f / ord_i, 2) if ord_i > 0 else 0.0,
            }

        out = []
        for i in range(14):
            d = series_start + timedelta(days=i)
            entry = day_map.get(d, {'net_revenue': 0.0, 'aov': 0.0})
            out.append({
                'date': d.isoformat(),
                'net_revenue': entry['net_revenue'],
                'aov': entry['aov'],
            })
        return out
