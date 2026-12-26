/** @odoo-module **/

import { Component, useState, useRef, onWillStart, onMounted, onWillUnmount, onPatched } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

import {
    clamp,
    formatVnNumber,
    formatMoneyParts,
    formatMoneyShort,
    formatMoneyFull,
    formatPct,
    formatSignedPct,
    formatSignedAbs,
    formatShortDate,
    mapQuadrant,
    mapPHuman,
    mapPeriodLabel,
    mapPrevPeriodLabel,
    mapAcqSource,
    mapSurveySource,
} from "./utils/formatters";
import { buildTreemapTiles } from "./utils/treemap_layout";
import { relaxLabels } from "./utils/label_relax";

const TIER_COLORS = ["#0D9488", "#2563EB", "#7C3AED", "#64748B", "#059669", "#D97706"];

const FLOW_GROUPS = {
    mem: ["mem_hub", "hub_net"],
    walk: ["walk_hub", "hub_net"],
    corp: ["corp_hub", "hub_net"],
    hub: ["mem_hub", "walk_hub", "corp_hub", "hub_net", "hub_leak"],
    leak: ["hub_leak", "leak_saved", "leak_lost"],
    net: ["mem_hub", "walk_hub", "corp_hub", "hub_net"],
    saved: ["hub_leak", "leak_saved"],
    lost: ["hub_leak", "leak_lost"],
    xr_0: ["xr_0_hub", "xr_hub_lost", "xr_hub_saved"],
    xr_1: ["xr_1_hub", "xr_hub_saved", "xr_hub_lost"],
    xr_2: ["xr_2_hub", "xr_hub_saved"],
    xr_hub: ["xr_0_hub", "xr_1_hub", "xr_2_hub", "xr_hub_saved", "xr_hub_lost"],
    xr_saved: ["xr_0_hub", "xr_1_hub", "xr_2_hub", "xr_hub_saved"],
    xr_lost: ["xr_0_hub", "xr_1_hub", "xr_hub_lost"],
};

const RELATED_NODES = {
    mem: ["mem", "hub", "net"],
    walk: ["walk", "hub", "net"],
    corp: ["corp", "hub", "net"],
    hub: ["mem", "walk", "corp", "hub", "net", "leak"],
    leak: ["hub", "leak", "saved", "lost"],
    net: ["mem", "walk", "corp", "hub", "net"],
    saved: ["hub", "leak", "saved"],
    lost: ["hub", "leak", "lost"],
    xr_0: ["xr_0", "xr_hub", "xr_lost", "xr_saved"],
    xr_1: ["xr_1", "xr_hub", "xr_saved", "xr_lost"],
    xr_2: ["xr_2", "xr_hub", "xr_saved"],
    xr_hub: ["xr_0", "xr_1", "xr_2", "xr_hub", "xr_saved", "xr_lost"],
    xr_saved: ["xr_0", "xr_1", "xr_2", "xr_hub", "xr_saved"],
    xr_lost: ["xr_0", "xr_1", "xr_hub", "xr_lost"],
};

const NODE_TIPS = {
    mem: { title: "Hội viên", lines: ["Nguồn doanh thu ổn định nhất toàn chuỗi"] },
    walk: { title: "Vãng lai", lines: ["Cơ hội chuyển đổi sang hội viên"] },
    corp: { title: "Khách B2B", lines: ["Giá trị hợp đồng & hóa đơn cao"] },
    hub: { title: "Doanh thu thuần", lines: ["Đã khấu trừ hoàn & hủy đơn"] },
    leak: { title: "Thất thoát & Sự cố", lines: ["Hoàn hủy và hóa đơn phát sinh phản ánh", "Bấm để xem phân tích nguyên nhân (X-Ray)"] },
    net: { title: "Doanh thu ổn định", lines: ["Đơn hàng không phát sinh sự cố"] },
    saved: { title: "Doanh thu thu hồi", lines: ["Doanh thu quay lại sau xử lý sự cố"] },
    lost: { title: "Thất thoát ròng", lines: ["Dư địa có thể cải thiện"] },
    xr_hub: { title: "Tỷ lệ thu hồi", lines: ["Tốc độ dòng phản ánh thời gian xử lý (MTTR)"] },
    xr_saved: { title: "Doanh thu thu hồi", lines: ["Ghi nhận tối đa 1 lần mỗi hóa đơn"] },
    xr_lost: { title: "Thất thoát ròng", lines: ["Tập trung ở nhóm thu hồi thấp & xử lý chậm"] },
};

export class FnbBodExecutiveDashboard extends Component {
    static template = "crm_fnb_customer_care.FnbBodExecutiveDashboard";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");

        this.rootRef = useRef("root");
        this.lensTrackRef = useRef("lensTrack");
        this.flowStageRef = useRef("flowStage");
        this.flowCanvasRef = useRef("flowCanvas");
        this.tmStageRef = useRef("tmStage");
        this.palInputRef = useRef("palInput");
        this.tooltipRef = useRef("tooltip");
        this.tooltipTitleRef = useRef("tooltipTitle");
        this.tooltipBodyRef = useRef("tooltipBody");
        this.tmMainLayerRef = useRef("tmMainLayer");
        this.tmDrillLayerRef = useRef("tmDrillLayer");
        this.matrixWrapRef = useRef("matrixWrap");

        // Direct DOM refs for zero-rerender rollNumber & sparkline scrub
        this.revNumRef = useRef("revNum");
        this.revUnitRef = useRef("revUnit");
        this.aovNumRef = useRef("aovNum");
        this.aovUnitRef = useRef("aovUnit");
        this.csatNumRef = useRef("csatNum");
        this.npsNumRef = useRef("npsNum");
        this.slaNumRef = useRef("slaNum");
        this.recRateNumRef = useRef("recRateNum");
        this.revSparkLineRef = useRef("revSparkLine");
        this.revSparkDotRef = useRef("revSparkDot");
        this.revSparkLastDotRef = useRef("revSparkLastDot");
        this.revSparkNoteRef = useRef("revSparkNote");
        this.aovSparkLineRef = useRef("aovSparkLine");
        this.aovSparkDotRef = useRef("aovSparkDot");
        this.aovSparkLastDotRef = useRef("aovSparkLastDot");
        this.aovSparkNoteRef = useRef("aovSparkNote");

        // Flow node refs
        this.fnMemRef = useRef("fnMem");
        this.fnWalkRef = useRef("fnWalk");
        this.fnCorpRef = useRef("fnCorp");
        this.fnHubRef = useRef("fnHub");
        this.fnLeakRef = useRef("fnLeak");
        this.fnNetRef = useRef("fnNet");
        this.fnSavedRef = useRef("fnSaved");
        this.fnLostRef = useRef("fnLost");
        this.xrHubRef = useRef("xrHub");
        this.xrSavedRef = useRef("xrSaved");
        this.xrLostRef = useRef("xrLost");

        this.lenses = [
            { key: "all", label: "Tổng quan" },
            { key: "biz", label: "Kinh doanh" },
            { key: "cust", label: "Khách hàng" },
            { key: "branch", label: "Chi nhánh" },
        ];
        this.periodOptions = [
            { key: "wtd", label: "Tuần" },
            { key: "mtd", label: "Tháng" },
            { key: "qtd", label: "Quý" },
            { key: "ytd", label: "Năm" },
        ];

        this.state = useState({
            isLoading: true,
            errorMode: null, // null | 'forbidden' | 'network'
            errorMessage: "",
            data: null,
            lens: "all",
            lensLeft: 0,
            lensWidth: 92,
            periodPreset: "mtd",
            selectedBranchId: null,
            recoveryWindow: 30,
            isScrolled: false,
            showTicker: false,
            compareOpen: false,
            cmpA: null,
            cmpB: null,
            simRecAdd: 0,
            simLeakCut: 0,
            flowXray: false,
            causeMode: "rev", // 'rev' | 'cnt'
            drillCauseId: null,
            drillOrigin: "50% 50%",
            channelTab: "acq", // 'acq' | 'srv'
            tmWidth: 0,
            tmHeight: 356,
            drawer: null,
            paletteOpen: false,
            paletteQuery: "",
        });

        // Non-reactive hover state (0 OWL re-renders on hover/sweep)
        this._hoveredFlowNode = null;
        this._hoveredFlowLaneSet = null;
        this._hoverTmId = null;
        this._hoverBranchId = null;
        this._revSparkIdx = null;
        this._aovSparkIdx = null;
        this._tipVisible = false;
        this._tipX = 0;
        this._tipY = 0;
        this._tipRafId = null;

        // Non-reactive caches for 60FPS performance & zero layout thrashing
        this._animCurrent = { rev: 0, aov: 0, csat: 0, nps: 0, sla: 0, recRate: 0 };
        this._loadSeq = 0;
        this._flowRafId = null;
        this._rollRafId = null;
        this._scrollRafId = null;
        this._flowLanes = [];
        this._flowParticles = [];
        this._flowLaneSig = "";
        this._flowW = 0;
        this._flowH = 0;
        this._flowDirty = true;
        this._isFlowVisible = true;
        this._obsTmEl = null;
        this._obsFlowEl = null;
        this._lastLens = null;
        this._resizeObserver = null;
        this._flowIntersectionObserver = null;
        this._resizeTimer = null;

        this._onScroll = () => {
            if (this._scrollRafId) return;
            this._scrollRafId = requestAnimationFrame(() => {
                this._scrollRafId = null;
                const el = this.rootRef.el;
                if (!el) return;
                const st = el.scrollTop || 0;
                const nextScrolled = st > 16;
                const nextTicker = st > 280;
                if (this.state.isScrolled !== nextScrolled) {
                    this.state.isScrolled = nextScrolled;
                }
                if (this.state.showTicker !== nextTicker) {
                    this.state.showTicker = nextTicker;
                }
            });
        };

        this._onKeyDown = (ev) => {
            if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") {
                ev.preventDefault();
                this.openPalette();
                return;
            }
            if (ev.key === "Escape") {
                if (this.state.paletteOpen) {
                    this.state.paletteOpen = false;
                } else if (this.state.drawer) {
                    this.state.drawer = null;
                } else if (this.state.drillCauseId !== null) {
                    this.exitTreemapDrill();
                }
            }
        };

        this._onResize = () => {
            clearTimeout(this._resizeTimer);
            this._resizeTimer = setTimeout(() => {
                this._measureLensIndicator();
                this._measureTreemapStage();
                this._syncFlowCanvas();
            }, 90);
        };

        onWillStart(async () => {
            await this.loadMetrics();
        });

        onMounted(() => {
            if (this.rootRef.el) {
                this.rootRef.el.addEventListener("scroll", this._onScroll, { passive: true });
            }
            window.addEventListener("keydown", this._onKeyDown);
            window.addEventListener("resize", this._onResize);

            if (typeof ResizeObserver !== "undefined") {
                this._resizeObserver = new ResizeObserver(() => {
                    this._measureTreemapStage();
                    this._flowDirty = true;
                    this._syncFlowCanvas();
                });
            }
            if (typeof IntersectionObserver !== "undefined") {
                this._flowIntersectionObserver = new IntersectionObserver(
                    (entries) => {
                        for (const entry of entries) {
                            this._isFlowVisible = entry.isIntersecting;
                        }
                    },
                    { root: this.rootRef.el || null, threshold: 0.01 }
                );
            }
            this._attachObservers();
            this._measureLensIndicator();
            this._lastLens = this.state.lens;
            this._measureTreemapStage();
            this._startFlowLoop();
        });

        onPatched(() => {
            if (this._obsTmEl !== this.tmStageRef.el || this._obsFlowEl !== this.flowStageRef.el) {
                this._attachObservers();
                this._measureTreemapStage();
                this._flowDirty = true;
            }
            if (this._lastLens !== this.state.lens) {
                this._lastLens = this.state.lens;
                this._measureLensIndicator();
                this._flowDirty = true;
            }
            if (this._flowDirty) {
                this._flowDirty = false;
                this._syncFlowCanvas();
            }
        });

        onWillUnmount(() => {
            if (this._flowRafId) {
                cancelAnimationFrame(this._flowRafId);
                this._flowRafId = null;
            }
            if (this._rollRafId) {
                cancelAnimationFrame(this._rollRafId);
                this._rollRafId = null;
            }
            if (this._scrollRafId) {
                cancelAnimationFrame(this._scrollRafId);
                this._scrollRafId = null;
            }
            if (this._tipRafId) {
                cancelAnimationFrame(this._tipRafId);
                this._tipRafId = null;
            }
            if (this._resizeObserver) {
                this._resizeObserver.disconnect();
                this._resizeObserver = null;
            }
            if (this._flowIntersectionObserver) {
                this._flowIntersectionObserver.disconnect();
                this._flowIntersectionObserver = null;
            }
            if (this.rootRef.el) {
                this.rootRef.el.removeEventListener("scroll", this._onScroll);
            }
            window.removeEventListener("keydown", this._onKeyDown);
            window.removeEventListener("resize", this._onResize);
            clearTimeout(this._resizeTimer);
        });
    }

    _attachObservers() {
        this._obsTmEl = this.tmStageRef.el || null;
        this._obsFlowEl = this.flowStageRef.el || null;
        if (this._resizeObserver) {
            this._resizeObserver.disconnect();
            if (this._obsTmEl) {
                this._resizeObserver.observe(this._obsTmEl);
            }
            if (this._obsFlowEl) {
                this._resizeObserver.observe(this._obsFlowEl);
            }
        }
        if (this._flowIntersectionObserver) {
            this._flowIntersectionObserver.disconnect();
            if (this._obsFlowEl) {
                this._flowIntersectionObserver.observe(this._obsFlowEl);
            }
        }
    }

    async loadMetrics() {
        const reqId = ++this._loadSeq;
        this.state.isLoading = true;
        this.state.errorMode = null;
        this.state.errorMessage = "";
        try {
            const payload = await this.orm.call(
                "crm.fnb.executive.dashboard",
                "get_bod_metrics",
                [],
                {
                    period_preset: this.state.periodPreset,
                    branch_id: this.state.selectedBranchId || null,
                    recovery_window_days: this.state.recoveryWindow,
                }
            );
            // Ignore stale responses if user clicked another filter rapidly
            if (reqId !== this._loadSeq) return;
            const prevHadData = Boolean(this.state.data);
            this.state.data = payload;
            this.state.drillCauseId = null;
            this._applyFlowHover(null);
            this._applyTreemapHover(null);
            this._applyBranchHover(null);
            this._resetSparklineDom("rev");
            this._resetSparklineDom("aov");
            this.hideTooltip();
            this._flowDirty = true;

            const branches = payload?.pillar_4_governance?.g02_branch_dual_score?.branches || [];
            if (branches.length >= 2) {
                const validIds = new Set(branches.map((b) => b.branch_id));
                if (!validIds.has(this.state.cmpA)) {
                    this.state.cmpA = branches[0].branch_id;
                }
                if (!validIds.has(this.state.cmpB) || this.state.cmpB === this.state.cmpA) {
                    this.state.cmpB = branches.find((b) => b.branch_id !== this.state.cmpA)?.branch_id || branches[0].branch_id;
                }
            }
            if (prevHadData) {
                this._animateHeroNumbers(payload);
            } else {
                this._syncAnimCurrent(payload);
            }
        } catch (err) {
            if (reqId !== this._loadSeq) return;
            const msg = String(err?.data?.message || err?.message || err || "");
            const excName = String(err?.data?.name || err?.exceptionName || "");
            if (
                excName.includes("AccessError") ||
                msg.toLowerCase().includes("không có quyền") ||
                msg.toLowerCase().includes("access")
            ) {
                this.state.errorMode = "forbidden";
                this.state.errorMessage = "Chỉ Giám đốc Vận hành (BOD/OM) và Quản trị hệ thống mới có quyền xem dữ liệu tài chính & điều hành.";
            } else {
                this.state.errorMode = "network";
                this.state.errorMessage = msg || "Đã xảy ra lỗi khi truy vấn dữ liệu từ máy chủ.";
            }
            this.state.data = null;
        } finally {
            if (reqId === this._loadSeq) {
                this.state.isLoading = false;
            }
        }
    }

    async refreshData() {
        await this.loadMetrics();
    }

    // =========================================================================
    // Filters & Navigation Controls
    // =========================================================================
    setLens(key) {
        this.state.lens = key;
        this._applyFlowHover(null);
        this._applyTreemapHover(null);
        this._applyBranchHover(null);
        this.hideTooltip();
        setTimeout(() => {
            this._measureLensIndicator();
            this._measureTreemapStage();
            this._syncFlowCanvas();
        }, 40);
    }

    async setPeriod(preset) {
        if (this.state.periodPreset === preset) return;
        this.state.periodPreset = preset;
        await this.loadMetrics();
    }

    async selectBranch(branchId) {
        const nextId = branchId || null;
        this._applyBranchHover(null);
        this.hideTooltip();
        if (this.state.selectedBranchId === nextId) {
            if (nextId !== null) {
                this.state.selectedBranchId = null;
                await this.loadMetrics();
            }
            return;
        }
        this.state.selectedBranchId = nextId;
        await this.loadMetrics();
    }

    async setRecoveryWindow(win) {
        if (this.state.recoveryWindow === win) return;
        this.state.recoveryWindow = win;
        await this.loadMetrics();
    }

    toggleCompare() {
        this.state.compareOpen = !this.state.compareOpen;
    }

    onCompareChangeA(ev) {
        this.state.cmpA = parseInt(ev.target.value, 10) || null;
    }

    onCompareChangeB(ev) {
        this.state.cmpB = parseInt(ev.target.value, 10) || null;
    }

    onSimRecInput(ev) {
        this.state.simRecAdd = parseInt(ev.target.value, 10) || 0;
    }

    onSimLeakInput(ev) {
        this.state.simLeakCut = parseInt(ev.target.value, 10) || 0;
    }

    resetSim() {
        this.state.simRecAdd = 0;
        this.state.simLeakCut = 0;
    }

    _syncAnimCurrent(payload) {
        this._animCurrent = {
            rev: Number(payload?.pillar_1_pos?.b01_net_revenue?.total?.current || 0),
            aov: Number(payload?.pillar_1_pos?.b03_aov_orders?.aov?.current || 0),
            csat: Number(payload?.pillar_3_cx_recovery?.x01_csat_and_qr?.csat_avg?.current || 0),
            nps: Number(payload?.pillar_3_cx_recovery?.x02_nps?.nps?.current || 0),
            sla: Number(payload?.pillar_3_cx_recovery?.x03_sla_and_mttr?.sla_compliance_pct?.current || 0),
            recRate: Number(payload?.pillar_3_cx_recovery?.x04_recovery_and_revenue?.recovery_rate_pct?.current || 0),
        };
    }

    _writeHeroDom(vals) {
        const rp = formatMoneyParts(vals.rev);
        if (this.revNumRef.el) this.revNumRef.el.textContent = rp.numStr;
        if (this.revUnitRef.el) this.revUnitRef.el.textContent = rp.unitStr;
        const ap = formatMoneyParts(vals.aov);
        if (this.aovNumRef.el) this.aovNumRef.el.textContent = ap.numStr;
        if (this.aovUnitRef.el) this.aovUnitRef.el.textContent = ap.unitStr;
        if (this.csatNumRef.el) this.csatNumRef.el.textContent = formatVnNumber(vals.csat, 2);
        if (this.npsNumRef.el) {
            this.npsNumRef.el.textContent = vals.nps > 0 ? `+${formatVnNumber(vals.nps, 1)}` : formatVnNumber(vals.nps, 1);
        }
        if (this.slaNumRef.el) this.slaNumRef.el.textContent = formatVnNumber(vals.sla, 1);
        if (this.recRateNumRef.el) this.recRateNumRef.el.textContent = formatVnNumber(vals.recRate, 1);
    }

    _animateHeroNumbers(payload) {
        if (this._rollRafId) {
            cancelAnimationFrame(this._rollRafId);
            this._rollRafId = null;
        }
        const targets = {
            rev: Number(payload?.pillar_1_pos?.b01_net_revenue?.total?.current || 0),
            aov: Number(payload?.pillar_1_pos?.b03_aov_orders?.aov?.current || 0),
            csat: Number(payload?.pillar_3_cx_recovery?.x01_csat_and_qr?.csat_avg?.current || 0),
            nps: Number(payload?.pillar_3_cx_recovery?.x02_nps?.nps?.current || 0),
            sla: Number(payload?.pillar_3_cx_recovery?.x03_sla_and_mttr?.sla_compliance_pct?.current || 0),
            recRate: Number(payload?.pillar_3_cx_recovery?.x04_recovery_and_revenue?.recovery_rate_pct?.current || 0),
        };
        const starts = { ...this._animCurrent };
        const t0 = performance.now();
        const dur = 460;
        const step = (now) => {
            const p = Math.min(1, (now - t0) / dur);
            const e = 1 - Math.pow(1 - p, 4);
            const cur = {
                rev: p >= 1 ? targets.rev : starts.rev + (targets.rev - starts.rev) * e,
                aov: p >= 1 ? targets.aov : starts.aov + (targets.aov - starts.aov) * e,
                csat: p >= 1 ? targets.csat : starts.csat + (targets.csat - starts.csat) * e,
                nps: p >= 1 ? targets.nps : starts.nps + (targets.nps - starts.nps) * e,
                sla: p >= 1 ? targets.sla : starts.sla + (targets.sla - starts.sla) * e,
                recRate: p >= 1 ? targets.recRate : starts.recRate + (targets.recRate - starts.recRate) * e,
            };
            this._animCurrent = cur;
            this._writeHeroDom(cur);
            if (p < 1) {
                this._rollRafId = requestAnimationFrame(step);
            } else {
                this._rollRafId = null;
            }
        };
        this._rollRafId = requestAnimationFrame(step);
    }

    toggleXray() {
        this.state.flowXray = !this.state.flowXray;
        this._applyFlowHover(null);
        this._flowDirty = true;
        this.hideTooltip();
    }

    setCauseMode(mode) {
        this._applyTreemapHover(null);
        this.hideTooltip();
        this.state.causeMode = mode;
    }

    setChannelTab(tab) {
        this.state.channelTab = tab;
    }

    _measureLensIndicator() {
        const track = this.lensTrackRef.el;
        if (!track) return;
        const activeBtn = track.querySelector(".lens-btn.active");
        if (!activeBtn) return;
        this.state.lensLeft = activeBtn.offsetLeft - 3;
        this.state.lensWidth = activeBtn.offsetWidth;
    }

    _measureTreemapStage() {
        const stage = this.tmStageRef.el;
        if (!stage) return;
        const w = stage.clientWidth;
        const h = stage.clientHeight;
        if (w >= 20 && Math.abs(w - this.state.tmWidth) > 1) {
            this.state.tmWidth = w;
        }
        if (h >= 20 && Math.abs(h - this.state.tmHeight) > 1) {
            this.state.tmHeight = h;
        }
    }

    // =========================================================================
    // Computed View Getters (Zero Mock Data)
    // =========================================================================
    get showBranchesSection() {
        return ["all", "biz", "branch"].includes(this.state.lens);
    }

    get showCustomersSection() {
        return ["all", "cust"].includes(this.state.lens);
    }

    get branchList() {
        return this.state.data?.pillar_4_governance?.g02_branch_dual_score?.branches || [];
    }

    get activeBranchLabel() {
        if (!this.state.selectedBranchId) return "Toàn chuỗi";
        const found = this.branchList.find((b) => b.branch_id === this.state.selectedBranchId);
        return found ? found.branch_name : "Chi nhánh";
    }

    get scopeSummaryText() {
        const meta = this.state.data?.meta;
        const pLbl = mapPeriodLabel(this.state.periodPreset);
        if (!meta) return `${this.activeBranchLabel} · ${pLbl}`;
        return `${this.activeBranchLabel} · ${pLbl} (${formatShortDate(meta.date_from)}–${formatShortDate(meta.date_to)})`;
    }

    get prevPeriodLabel() {
        return mapPrevPeriodLabel(this.state.periodPreset);
    }

    get heroView() {
        const d = this.state.data;
        if (!d) return {};
        const b01 = d.pillar_1_pos.b01_net_revenue;
        const b02 = d.pillar_1_pos.b02_gross_margin;
        const b03 = d.pillar_1_pos.b03_aov_orders;
        const b04 = d.pillar_1_pos.b04_refunds;
        const b05 = d.pillar_1_pos.b05_incident_orders;
        const x01 = d.pillar_3_cx_recovery.x01_csat_and_qr;
        const x02 = d.pillar_3_cx_recovery.x02_nps;
        const x03 = d.pillar_3_cx_recovery.x03_sla_and_mttr;
        const x04 = d.pillar_3_cx_recovery.x04_recovery_and_revenue;
        const series = d.meta?.daily_series_14d || [];

        const revLive = b01.total.current;
        const aovLive = b03.aov.current;

        const revPill = mapPHuman(b01.total.p_human_state);
        const aovPill = mapPHuman(b03.aov.p_human_state);
        const cxStates = [x01.csat_avg.p_human_state, x02.nps.p_human_state, x03.sla_compliance_pct.p_human_state, x04.recovery_rate_pct.p_human_state];
        let cxPill = mapPHuman("in_progress");
        if (cxStates.every((s) => s === "achieved")) cxPill = mapPHuman("achieved");
        else if (cxStates.includes("failed")) cxPill = mapPHuman("failed");
        else if (cxStates.includes("warning")) cxPill = mapPHuman("warning");

        const csatVal = Number(x01.csat_avg.current || 0);
        const npsVal = Number(x02.nps.current || 0);
        const csatAnim = csatVal;
        const npsAnim = npsVal;
        const slaAnim = Number(x03.sla_compliance_pct.current || 0);
        const recRateAnim = Number(x04.recovery_rate_pct.current || 0);

        return {
            revDisplay: formatMoneyParts(revLive),
            revTicker: formatMoneyShort(b01.total.current),
            revPill,
            revDeltaText: b01.total.delta_pct !== null ? formatSignedPct(b01.total.delta_pct) : "—",
            revDeltaIsUp: (b01.total.delta_pct ?? 0) >= 0,
            revDeltaCls: b01.total.delta_pct === null ? "neutral" : b01.total.delta_pct >= 0 ? "up" : "down",
            revGoalText: b01.total.target ? `Mục tiêu: ${formatMoneyShort(b01.total.target)}` : "Chưa giao KPI kỳ này",
            revAchText: b01.total.achievement_rate !== null ? `${formatVnNumber(b01.total.achievement_rate, 1)}%` : "—",
            revGoalPct: clamp(b01.total.achievement_rate || 0, 0, 100),
            memShare: formatVnNumber(b01.breakdown.member_share_pct || 0, 1).replace(",", "."),
            walkShare: formatVnNumber(b01.breakdown.walkin_share_pct || 0, 1).replace(",", "."),
            b2bShare: formatVnNumber(b01.breakdown.b2b_share_pct || 0, 1).replace(",", "."),
            hasCostData: Boolean(b02.has_cost_data),
            grossProfitShort: b02.has_cost_data ? formatMoneyShort(b02.gross_profit.current) : "—",
            grossProfitDelta: b02.gross_profit.delta_pct !== null ? `${formatSignedPct(b02.gross_profit.delta_pct)} so kỳ trước` : "Giá vốn POS",
            marginPctText: b02.has_cost_data ? formatPct(b02.margin_pct.current, 1) : "—",
            marginDeltaText: b02.margin_pct.delta_abs !== null ? `${formatSignedAbs(b02.margin_pct.delta_abs, 1, " điểm %")}` : "Biên gộp",

            aovDisplay: formatMoneyParts(aovLive),
            aovTicker: formatMoneyShort(b03.aov.current),
            aovPill,
            aovDeltaText: b03.aov.delta_pct !== null ? formatSignedPct(b03.aov.delta_pct) : "—",
            aovDeltaCls: b03.aov.delta_pct === null ? "neutral" : b03.aov.delta_pct >= 0 ? "up" : "down",
            validOrderCount: formatVnNumber(b03.valid_order_count.current || 0, 0),
            aovGoalText: b03.aov.target ? `Mục tiêu: ${formatMoneyShort(b03.aov.target)}` : "Chưa giao KPI kỳ này",
            aovAchText: b03.aov.achievement_rate !== null ? `${formatVnNumber(b03.aov.achievement_rate, 1)}%` : "—",
            aovGoalPct: clamp(b03.aov.achievement_rate || 0, 0, 100),
            refundRateText: formatVnNumber(b04.refund_rate_pct.current || 0, 2),
            refundAmtShort: formatMoneyShort(b04.refund_amount || 0),
            refundCnt: b04.refund_order_count || 0,
            incRateText: formatVnNumber(b05.incident_order_rate_pct.current || 0, 2),
            incAmtShort: formatMoneyShort(b05.impacted_revenue.current || 0),
            incOntimeText: formatVnNumber(b05.incident_on_time_rate_pct || 0, 0),

            cxPill,
            csatText: formatVnNumber(csatAnim, 2),
            csatDotColor: csatVal >= 4.4 ? "#059669" : csatVal >= 3.8 ? "#D97706" : "#DC2626",
            qrRateText: formatVnNumber(x01.qr_bill_review_rate_pct.current || 0, 1),
            csatDeltaText: x01.csat_avg.delta_abs !== null ? formatSignedAbs(x01.csat_avg.delta_abs, 2) : "—",
            npsText: npsAnim > 0 ? `+${formatVnNumber(npsAnim, 1)}` : formatVnNumber(npsAnim, 1),
            npsDotColor: npsVal >= 30 ? "#059669" : npsVal >= 0 ? "#D97706" : "#DC2626",
            promPctText: formatVnNumber(x02.promoters_pct || 0, 0),
            detPctText: formatVnNumber(x02.detractors_pct || 0, 0),
            slaText: formatVnNumber(slaAnim, 1),
            mttrText: formatVnNumber(x03.mttr_hours.current || 0, 1),
            slaDeltaText: x03.sla_compliance_pct.delta_abs !== null ? `${formatSignedAbs(x03.sla_compliance_pct.delta_abs, 1, "%")}` : "—",
            recRateText: formatVnNumber(recRateAnim, 1),
            recRevShort: formatMoneyShort(x04.recovered_revenue.current || 0),
        };
    }

    _buildSpark(field) {
        const series = this.state.data?.meta?.daily_series_14d || [];
        if (series.length < 2) {
            return { hasData: false };
        }
        const vals = series.map((s) => Number(s[field] || 0));
        const W = 260;
        const H = 38;
        const p = 4;
        const minV = Math.min(...vals) * 0.94;
        const maxV = Math.max(...vals, 1) * 1.05;
        const pts = vals.map((v, i) => ({
            x: p + (i / (vals.length - 1)) * (W - p * 2),
            y: p + (H - p * 2) - ((v - minV) / (maxV - minV || 1)) * (H - p * 2),
        }));
        const lineD = pts.map((pt, i) => `${i === 0 ? "M" : "L"}${pt.x.toFixed(1)},${pt.y.toFixed(1)}`).join(" ");
        const areaD = `${lineD} L${pts[pts.length - 1].x.toFixed(1)},${H} L${pts[0].x.toFixed(1)},${H} Z`;
        const lastIdx = pts.length - 1;
        return {
            hasData: true,
            lineD,
            areaD,
            lastPt: pts[lastIdx],
            note: `${formatShortDate(series[lastIdx].date)} · ${formatMoneyShort(vals[lastIdx])}`,
        };
    }

    get revSpark() {
        return this._buildSpark("net_revenue");
    }

    get aovSpark() {
        return this._buildSpark("aov");
    }

    _resetSparklineDom(which) {
        const isRev = which === "rev";
        if (isRev) this._revSparkIdx = null;
        else this._aovSparkIdx = null;
        const lineEl = isRev ? this.revSparkLineRef.el : this.aovSparkLineRef.el;
        const dotEl = isRev ? this.revSparkDotRef.el : this.aovSparkDotRef.el;
        const lastDotEl = isRev ? this.revSparkLastDotRef.el : this.aovSparkLastDotRef.el;
        const noteEl = isRev ? this.revSparkNoteRef.el : this.aovSparkNoteRef.el;
        if (lineEl) lineEl.style.display = "none";
        if (dotEl) dotEl.style.display = "none";
        if (lastDotEl) lastDotEl.style.display = "";
        const series = this.state.data?.meta?.daily_series_14d || [];
        const field = isRev ? "net_revenue" : "aov";
        if (noteEl && series.length >= 2) {
            const last = series[series.length - 1];
            noteEl.textContent = `${formatShortDate(last.date)} · ${formatMoneyShort(Number(last[field] || 0))}`;
        }
        const curVal = isRev
            ? Number(this.state.data?.pillar_1_pos?.b01_net_revenue?.total?.current || 0)
            : Number(this.state.data?.pillar_1_pos?.b03_aov_orders?.aov?.current || 0);
        const parts = formatMoneyParts(curVal);
        const numEl = isRev ? this.revNumRef.el : this.aovNumRef.el;
        const unitEl = isRev ? this.revUnitRef.el : this.aovUnitRef.el;
        if (numEl && this.state.data) numEl.textContent = parts.numStr;
        if (unitEl && this.state.data) unitEl.textContent = parts.unitStr;
    }

    onSparkMove(ev, which) {
        const series = this.state.data?.meta?.daily_series_14d || [];
        if (series.length < 2) return;
        const rect = ev.currentTarget.getBoundingClientRect();
        const ratio = clamp((ev.clientX - rect.left) / (rect.width || 1), 0, 1);
        const idx = Math.round(ratio * (series.length - 1));
        const isRev = which === "rev";
        if (isRev ? this._revSparkIdx === idx : this._aovSparkIdx === idx) return;
        if (this._rollRafId) {
            cancelAnimationFrame(this._rollRafId);
            this._rollRafId = null;
        }
        if (isRev) this._revSparkIdx = idx;
        else this._aovSparkIdx = idx;

        const field = isRev ? "net_revenue" : "aov";
        let minV = Infinity;
        let maxV = 1;
        for (let i = 0; i < series.length; i++) {
            const v = Number(series[i][field] || 0);
            if (v < minV) minV = v;
            if (v > maxV) maxV = v;
        }
        minV *= 0.94;
        maxV *= 1.05;
        const val = Number(series[idx][field] || 0);
        const W = 260;
        const H = 38;
        const p = 4;
        const x = (p + (idx / (series.length - 1)) * (W - p * 2)).toFixed(1);
        const y = (p + (H - p * 2) - ((val - minV) / (maxV - minV || 1)) * (H - p * 2)).toFixed(1);

        const lineEl = isRev ? this.revSparkLineRef.el : this.aovSparkLineRef.el;
        const dotEl = isRev ? this.revSparkDotRef.el : this.aovSparkDotRef.el;
        const lastDotEl = isRev ? this.revSparkLastDotRef.el : this.aovSparkLastDotRef.el;
        const noteEl = isRev ? this.revSparkNoteRef.el : this.aovSparkNoteRef.el;
        if (lineEl) {
            lineEl.setAttribute("x1", x);
            lineEl.setAttribute("x2", x);
            lineEl.style.display = "";
        }
        if (dotEl) {
            dotEl.setAttribute("cx", x);
            dotEl.setAttribute("cy", y);
            dotEl.style.display = "";
        }
        if (lastDotEl) lastDotEl.style.display = "none";
        if (noteEl) noteEl.textContent = `${formatShortDate(series[idx].date)} · ${formatMoneyShort(val)}`;

        const parts = formatMoneyParts(val);
        const numEl = isRev ? this.revNumRef.el : this.aovNumRef.el;
        const unitEl = isRev ? this.revUnitRef.el : this.aovUnitRef.el;
        if (numEl) numEl.textContent = parts.numStr;
        if (unitEl) unitEl.textContent = parts.unitStr;
    }

    onSparkLeave(which) {
        this._resetSparklineDom(which);
    }

    get exceptionsView() {
        const g01 = this.state.data?.pillar_4_governance?.g01_exceptions;
        if (!g01) return { totalCount: 0, rows: [] };
        const bid = this.state.selectedBranchId;
        const ticketBranch = bid ? [["branch_id", "=", bid]] : [];
        const partnerBranch = bid ? [["fnb_branch_id", "=", bid]] : [];
        const rows = [
            {
                key: "esc",
                label: "Vượt cấp lãnh đạo",
                count: g01.escalated_to_om_open_count || 0,
                tone: (g01.escalated_to_om_open_count || 0) > 0 ? "hot" : "safe",
                desc: "Các phiếu sự cố Tầng A đang mở đã được leo thang trực tiếp lên Ban Điều Hành (OM/BOD).",
                actionConfig: {
                    name: "Phiếu Vượt Cấp Lãnh Đạo",
                    type: "ir.actions.act_window",
                    res_model: "crm.fnb.ticket",
                    views: [[false, "list"], [false, "form"]],
                    domain: [["is_escalated_to_om", "=", true], ["stage_id.is_closed", "=", false], ...ticketBranch],
                },
                actionLabel: "Mở danh sách phiếu vượt cấp",
            },
            {
                key: "sla_late",
                label: "Quá hạn SLA",
                count: g01.sla_late_open_count || 0,
                tone: (g01.sla_late_open_count || 0) > 0 ? "hot" : "safe",
                desc: "Các phiếu sự cố đang mở đã vượt quá hạn chót cam kết SLA cần xử lý khẩn.",
                actionConfig: {
                    name: "Phiếu Quá Hạn SLA",
                    type: "ir.actions.act_window",
                    res_model: "crm.fnb.ticket",
                    views: [[false, "list"], [false, "form"]],
                    domain: [["sla_status", "=", "late"], ["stage_id.is_closed", "=", false], ...ticketBranch],
                },
                actionLabel: "Mở danh sách phiếu quá hạn",
            },
            {
                key: "cb_pend",
                label: "Chờ CSKH gọi lại",
                count: g01.callback_pending_count || 0,
                tone: (g01.callback_pending_count || 0) > 0 ? "warm" : "safe",
                desc: "Các phiếu cứu vãn khách hàng đang chờ quản lý/CSKH xác nhận kết quả cuộc gọi.",
                actionConfig: {
                    name: "Phiếu Chờ Gọi Cứu Vãn",
                    type: "ir.actions.act_window",
                    res_model: "crm.fnb.ticket",
                    views: [[false, "list"], [false, "form"]],
                    domain: [["callback_status", "=", "pending"], ...ticketBranch],
                },
                actionLabel: "Mở danh sách chờ gọi lại",
            },
            {
                key: "vip_sc",
                label: "VIP đón tiếp kín đáo",
                count: g01.vip_silent_care_active_count || 0,
                tone: (g01.vip_silent_care_active_count || 0) > 0 ? "warm" : "safe",
                desc: "Khách VIP đánh giá trung tính đang bật cờ chăm sóc ngầm để phục vụ đặc biệt lần ghé tiếp theo.",
                actionConfig: {
                    name: "Khách VIP Chăm Sóc Ngầm",
                    type: "ir.actions.act_window",
                    res_model: "res.partner",
                    views: [[false, "list"], [false, "form"]],
                    domain: [["fnb_vip_silent_care", "=", true], ["is_internal_user", "=", false], ...partnerBranch],
                },
                actionLabel: "Mở danh sách khách VIP",
            },
            {
                key: "arch",
                label: `Yêu cầu lưu trữ · ${formatVnNumber(g01.archive_request_ratio_pct || 0, 1)}%`,
                count: g01.archive_request_submitted_count || 0,
                tone: (g01.archive_request_submitted_count || 0) > 0 ? "hot" : "safe",
                desc: `Phiếu xin lưu trữ đang chờ OM phê duyệt. Trong kỳ phát sinh ${g01.archive_requests_in_period || 0}/${g01.tickets_created_in_period || 0} phiếu tạo mới.`,
                actionConfig: {
                    name: "Phiếu Lưu Trữ Chờ Duyệt",
                    type: "ir.actions.act_window",
                    res_model: "crm.fnb.archive.request",
                    views: [[false, "list"], [false, "form"]],
                    domain: [["state", "=", "submitted"], ...ticketBranch],
                },
                actionLabel: "Mở danh sách chờ duyệt lưu trữ",
            },
        ];
        const totalCount = rows.reduce((s, r) => s + r.count, 0);
        return { totalCount, rows };
    }

    get matrixView() {
        const g02 = this.state.data?.pillar_4_governance?.g02_branch_dual_score;
        const branches = g02?.branches || [];
        const threshold = Number(g02?.threshold || 75);
        const simRec = Number(this.state.simRecAdd || 0);
        const simLeak = Number(this.state.simLeakCut || 0);
        const simActive = simRec > 0 || simLeak > 0;

        const W = 640, H = 338, pL = 46, pR = 20, pT = 18, pB = 36;
        const pw = W - pL - pR;
        const ph = H - pT - pB;
        const splitPos = 0.44;
        const scalePos = (v) => {
            const cv = clamp(v, 40, 100);
            return cv <= threshold
                ? ((cv - 40) / (threshold - 40 || 1)) * splitPos
                : splitPos + ((cv - threshold) / (100 - threshold || 1)) * (1 - splitPos);
        };
        const mx = (v) => pL + scalePos(v) * pw;
        const my = (v) => pT + ph - scalePos(v) * ph;
        const tx = mx(threshold);
        const ty = my(threshold);

        const classify = (biz, cx) => {
            if (biz >= threshold && cx >= threshold) return "star";
            if (biz >= threshold && cx < threshold) return "brand_burn";
            if (biz < threshold && cx >= threshold) return "low_traffic";
            return "red_alert";
        };

        const counts = { star: 0, brand_burn: 0, low_traffic: 0, red_alert: 0 };
        let baseStar = 0;

        const maxRev = Math.max(...branches.map((b) => Number(b.components.net_revenue || 0)), 1);
        const rows = branches.map((b) => {
            const biz = Number(b.business_score || 0);
            const cx = Number(b.cx_score || 0);
            const leakPenalty = (Number(b.components.refund_rate_pct || 0) + Number(b.components.incident_order_rate_pct || 0)) * (simLeak / 100);
            const simBiz = clamp(biz + 0.15 * leakPenalty, 0, 100);
            const simCx = clamp(cx + 0.25 * simRec, 0, 100);
            const baseQ = mapQuadrant(b.quadrant).key;
            const simQ = simActive ? classify(simBiz, simCx) : baseQ;
            if (baseQ === "star") baseStar++;
            counts[simQ]++;
            return {
                ...b,
                biz,
                cx,
                simBiz,
                simCx,
                simBizText: formatVnNumber(simBiz, 0),
                simCxText: formatVnNumber(simCx, 0),
                baseQ,
                simQ,
                qMeta: mapQuadrant(simQ),
                baseCol: mapQuadrant(baseQ).dot,
                col: mapQuadrant(simQ).dot,
                revShort: formatMoneyShort(b.components.net_revenue || 0),
                r: 7.5 + (Number(b.components.net_revenue || 0) / maxRev) * 3.0,
            };
        }).sort((a, b) => (b.simBiz + b.simCx) - (a.simBiz + a.simCx));

        const plotItems = rows.map((row) => ({
            ...row,
            name: row.branch_name,
            bx: mx(row.biz),
            by: my(row.cx),
            sx: mx(row.simBiz),
            sy: my(row.simCx),
            ghostR: Math.max(5.5, row.r * 0.72),
            hasTrail: simActive && (Math.abs(mx(row.simBiz) - mx(row.biz)) > 1.5 || Math.abs(my(row.simCx) - my(row.cx)) > 1.5),
        }));
        const placed = relaxLabels(plotItems, { W, H, pL, pR, pT, pB }).map((it) => ({
            ...it,
            lx: clamp(it.sx, it.x + 8, it.x + it.w - 8),
            ly: it.sy > it.y + it.h / 2 ? it.y + it.h : it.y,
        }));

        // Deterministic what-if revenue projection from actual current data
        const b04 = this.state.data?.pillar_1_pos?.b04_refunds;
        const b05 = this.state.data?.pillar_1_pos?.b05_incident_orders;
        const x04 = this.state.data?.pillar_3_cx_recovery?.x04_recovery_and_revenue;
        const curRecRate = Number(x04?.recovery_rate_pct?.current || 0);
        const curRecRev = Number(x04?.recovered_revenue?.current || 0);
        const leakBase = Number(b04?.refund_amount || 0) + Number(b05?.impacted_revenue?.current || 0);
        const gainFromRec = curRecRate > 0 ? curRecRev * (simRec / Math.max(curRecRate, 10)) : Number(b05?.impacted_revenue?.current || 0) * (simRec / 100);
        const gainFromLeak = leakBase * (simLeak / 100);
        const totalGain = gainFromRec + gainFromLeak;
        const upgraded = Math.max(0, counts.star - baseStar);

        const ticks = [45, 60, threshold, 88, 100].map((val) => ({
            val,
            px: mx(val),
            py: my(val),
            isThresh: val === threshold,
        }));

        return {
            tx,
            ty,
            ticks,
            counts,
            upgraded,
            rows,
            placed,
            simGainShort: formatMoneyShort(totalGain),
            simSubText: simActive
                ? (upgraded > 0 ? `+${upgraded} chi nhánh lên Dẫn đầu` : "Hiệu suất dự phóng cải thiện")
                : "Dữ liệu hiện tại",
        };
    }

    get compareView() {
        const list = this.branchList;
        if (list.length < 2) return null;
        const a = list.find((b) => b.branch_id === this.state.cmpA) || list[0];
        const b = list.find((b) => b.branch_id === this.state.cmpB) || list[1];
        const bothHaveMargin = a.components.margin_pct !== null && b.components.margin_pct !== null;

        const defs = [
            {
                label: "Doanh thu thuần",
                av: Number(a.components.net_revenue || 0),
                bv: Number(b.components.net_revenue || 0),
                fmt: (v) => formatMoneyShort(v),
                hib: true,
            },
            bothHaveMargin
                ? {
                    label: "Biên lãi gộp",
                    av: Number(a.components.margin_pct || 0),
                    bv: Number(b.components.margin_pct || 0),
                    fmt: (v) => formatPct(v, 1),
                    hib: true,
                }
                : {
                    label: "Kiểm soát rò rỉ",
                    av: Number(a.components.leakage_control_score || 0),
                    bv: Number(b.components.leakage_control_score || 0),
                    fmt: (v) => `${formatVnNumber(v, 1)} đ`,
                    hib: true,
                },
            {
                label: "Giá trị TB (AOV)",
                av: Number(a.components.aov || 0),
                bv: Number(b.components.aov || 0),
                fmt: (v) => formatMoneyShort(v),
                hib: true,
            },
            {
                label: "Tỷ lệ hoàn hủy",
                av: Number(a.components.refund_rate_pct || 0),
                bv: Number(b.components.refund_rate_pct || 0),
                fmt: (v) => formatPct(v, 2),
                hib: false,
            },
            {
                label: "CSAT hài lòng",
                av: Number(a.components.csat_avg || 0),
                bv: Number(b.components.csat_avg || 0),
                fmt: (v) => `${formatVnNumber(v, 2)}★`,
                hib: true,
            },
            {
                label: "Cam kết SLA",
                av: Number(a.components.sla_compliance_pct || 0),
                bv: Number(b.components.sla_compliance_pct || 0),
                fmt: (v) => formatPct(v, 1),
                hib: true,
            },
            {
                label: "Tỷ lệ quay lại",
                av: Number(a.components.repeat_rate_pct || 0),
                bv: Number(b.components.repeat_rate_pct || 0),
                fmt: (v) => formatPct(v, 1),
                hib: true,
            },
        ];

        let winsA = 0;
        let winsB = 0;
        const rows = defs.map((df) => {
            const maxV = Math.max(Math.abs(df.av), Math.abs(df.bv), 0.001);
            let win = null;
            if (df.av !== df.bv) {
                if (df.hib) win = df.av > df.bv ? "a" : "b";
                else win = df.av < df.bv ? "a" : "b";
            }
            if (win === "a") winsA++;
            if (win === "b") winsB++;
            return {
                label: df.label,
                aText: df.fmt(df.av),
                bText: df.fmt(df.bv),
                aPct: clamp((Math.abs(df.av) / maxV) * 100, 0, 100),
                bPct: clamp((Math.abs(df.bv) / maxV) * 100, 0, 100),
                win,
            };
        });

        const takeaway = winsA === winsB
            ? `${a.branch_name} và ${b.branch_name} đang cân bằng (${winsA}–${winsB} chỉ số).`
            : winsA > winsB
                ? `${a.branch_name} dẫn trước ${b.branch_name} ở ${winsA}/${rows.length} chỉ số đối chiếu.`
                : `${b.branch_name} dẫn trước ${a.branch_name} ở ${winsB}/${rows.length} chỉ số đối chiếu.`;

        return { rows, takeaway };
    }

    get customersView() {
        const d = this.state.data;
        if (!d) return { tiers: [], careChips: [] };
        const c01 = d.pillar_2_customers.c01_tier_breakdown;
        const c02 = d.pillar_2_customers.c02_repeat_and_capture;
        const c03 = d.pillar_2_customers.c03_revenue_at_risk;
        const c04 = d.pillar_2_customers.c04_care_to_pos;

        const rawBuckets = [
            ...(c01.tiers || []).map((t, i) => ({
                key: `tier_${t.tier_id ?? "none"}_${i}`,
                label: t.tier_name,
                rev: Number(t.period_revenue || 0),
                subText: `${t.active_customer_count || 0} khách · ${t.order_count || 0} đơn`,
                color: TIER_COLORS[i % TIER_COLORS.length],
            })),
            {
                key: "b2b",
                label: "Doanh nghiệp (B2B)",
                rev: Number(c01.b2b_summary?.period_revenue || 0),
                subText: `${c01.b2b_summary?.active_customer_count || 0} DN · ${c01.b2b_summary?.order_count || 0} đơn`,
                color: "#2563EB",
            },
            {
                key: "walkin",
                label: "Vãng lai",
                rev: Number(c01.walkin_summary?.period_revenue || 0),
                subText: `${c01.walkin_summary?.order_count || 0} đơn`,
                color: "#94A3B8",
            },
        ];
        const maxRev = Math.max(...rawBuckets.map((b) => b.rev), 1);
        const tiers = rawBuckets.map((b) => ({
            ...b,
            barPct: clamp((b.rev / maxRev) * 100, b.rev > 0 ? 4 : 0, 100),
            revShort: formatMoneyShort(b.rev),
        }));

        const catLabels = [
            ["birthday", "Sinh nhật"],
            ["milestone", "Kỷ niệm năm"],
            ["near_promotion", "Sắp lên hạng"],
            ["downgrade_warning", "Duy trì hạng"],
            ["vip_silent_care", "Chăm sóc VIP"],
        ];
        const careChips = catLabels.map(([key, label]) => {
            const c = c04.by_category?.[key] || { cared: 0, returned: 0, revenue: 0 };
            return {
                key,
                label,
                cared: c.cared || 0,
                returned: c.returned || 0,
                rate: c.cared ? Math.round((c.returned / c.cared) * 100) : 0,
            };
        });

        return {
            newCustCount: c01.new_customers_acquired?.current || 0,
            tiers,
            repeatPct: formatVnNumber(c02.repeat_rate_pct?.current || 0, 1),
            capturePct: formatVnNumber(c02.member_capture_rate_pct?.current || 0, 1),
            riskRevShort: formatMoneyShort(c03.total_at_risk_revenue?.current || 0),
            riskPartners: c03.total_at_risk_partners || 0,
            careConvPct: formatVnNumber(c04.conversion_rate_pct?.current || 0, 1),
            careRevShort: formatMoneyShort(c04.attributed_revenue?.current || 0),
            careChips,
        };
    }

    get flowView() {
        const d = this.state.data;
        if (!d) return { topCauses: [], zones: [] };
        const b01 = d.pillar_1_pos.b01_net_revenue;
        const b04 = d.pillar_1_pos.b04_refunds;
        const b05 = d.pillar_1_pos.b05_incident_orders;
        const x03 = d.pillar_3_cx_recovery.x03_sla_and_mttr;
        const x04 = d.pillar_3_cx_recovery.x04_recovery_and_revenue;
        const g03 = d.pillar_4_governance.g03_pareto_incidents;

        const netRev = Number(b01.total.current || 0);
        const refAmt = Number(b04.refund_amount || 0);
        const impRev = Number(b05.impacted_revenue.current || 0);
        const savedRev = Number(x04.recovered_revenue.current || 0);
        const recRate = Number(x04.recovery_rate_pct.current || 0);
        const mttr = Number(x03.mttr_hours.current || 0);
        const leakTotal = refAmt + impRev;
        const stableRev = Math.max(0, netRev - impRev);
        const lostNet = Math.max(0, refAmt + impRev * (1 - recRate / 100));
        const roiMult = impRev > 0 ? savedRev / impRev : 0;

        const causeClasses = [
            { cls: "fn-cause-hard", dot: "#DC2626" },
            { cls: "fn-cause-mid", dot: "#D97706" },
            { cls: "fn-cause-easy", dot: "#059669" },
        ];
        const topCauses = (g03.items || []).slice(0, 3).map((it, idx) => ({
            id: `xr_${it.ticket_type_id ?? idx}`,
            name: it.ticket_type_name,
            valShort: formatMoneyShort(it.impacted_revenue || 0),
            sub: `${it.ticket_count || 0} phiếu${it.recovery_rate_pct !== null && it.recovery_rate_pct !== undefined ? ` · Thu hồi ${formatVnNumber(it.recovery_rate_pct, 0)}%` : ""}`,
            cls: causeClasses[idx]?.cls || "fn-cause-easy",
            dot: causeClasses[idx]?.dot || "#64748B",
        }));

        const z = x04.drilldown_ds_ccre_zones || {};
        const zList = [
            { key: "ZONE_SAFE", label: "Rất hài lòng", count: z.ZONE_SAFE || 0, color: "#059669" },
            { key: "ZONE_NEUTRAL", label: "Trung lập", count: z.ZONE_NEUTRAL || 0, color: "#94A3B8" },
            { key: "ZONE_WARNING", label: "Cần lưu tâm", count: z.ZONE_WARNING || 0, color: "#D97706" },
            { key: "ZONE_CRITICAL", label: "Rủi ro rời bỏ", count: z.ZONE_CRITICAL || 0, color: "#DC2626" },
        ];
        const zTotal = zList.reduce((s, r) => s + r.count, 0) || 1;
        const zones = zList.map((r) => ({ ...r, pct: (r.count / zTotal) * 100 }));

        return {
            memShort: formatMoneyShort(b01.breakdown.member_revenue || 0),
            walkShort: formatMoneyShort(b01.breakdown.walkin_revenue || 0),
            b2bShort: formatMoneyShort(b01.breakdown.b2b_revenue || 0),
            hubShort: formatMoneyShort(netRev),
            leakShort: formatMoneyShort(leakTotal),
            leakSub: `Hoàn ${formatMoneyShort(refAmt)} · Sự cố ${formatMoneyShort(impRev)}`,
            stableShort: formatMoneyShort(stableRev),
            savedShort: formatMoneyShort(savedRev),
            savedSub: `${x04.recovered_partners_count || 0} khách · ${x04.recovered_order_count || 0} đơn`,
            lostShort: formatMoneyShort(lostNet),
            isCongested: mttr > 4.5,
            roiText: impRev > 0
                ? `ROI Thu hồi: ${formatVnNumber(roiMult, 2)}× giá trị sự cố (${this.state.recoveryWindow}N)`
                : `Chưa phát sinh sự cố gắn hóa đơn trong kỳ (${this.state.recoveryWindow}N)`,
            topCauses,
            zones,
        };
    }

    get paretoItems() {
        return this.state.data?.pillar_4_governance?.g03_pareto_incidents?.items || [];
    }

    get drillCauseItem() {
        if (this.state.drillCauseId === null) return null;
        return this.paretoItems.find((it) => (it.ticket_type_id ?? "none") === this.state.drillCauseId) || null;
    }

    _styleForTreemapItem(recRate, rankIdx) {
        const hasSplit = recRate !== null && recRate !== undefined;
        if (!hasSplit) {
            const palette = [
                "linear-gradient(155deg, #991B1B 0%, #DC2626 100%)",
                "linear-gradient(155deg, #C2410C 0%, #EA580C 100%)",
                "linear-gradient(155deg, #B45309 0%, #D97706 100%)",
                "linear-gradient(155deg, #0F766E 0%, #0D9488 100%)",
                "linear-gradient(155deg, #334155 0%, #475569 100%)",
            ];
            return { hasSplit: false, baseBg: palette[rankIdx % palette.length], lossBg: "", lossPct: 100, savePct: 0 };
        }
        const savePct = Math.round(clamp(recRate, 0, 100));
        const lossPct = 100 - savePct;
        const lossBg = savePct < 65
            ? "linear-gradient(155deg, #991B1B 0%, #DC2626 100%)"
            : "linear-gradient(155deg, #C2410C 0%, #EA580C 100%)";
        return { hasSplit: true, baseBg: "#0F766E", lossBg, lossPct, savePct };
    }

    get treemapCauseTiles() {
        const W = this.state.tmWidth || 620;
        const H = this.state.tmHeight || 356;
        const isRev = this.state.causeMode === "rev";
        const mapped = this.paretoItems.map((it, idx) => {
            const rawVal = isRev ? Number(it.impacted_revenue || 0) : Number(it.ticket_count || 0);
            const fallbackWeight = isRev ? (rawVal > 0 ? rawVal : Number(it.ticket_count || 1) * 0.01) : rawVal;
            const style = this._styleForTreemapItem(it.recovery_rate_pct, idx);
            const byBranch = it.by_branch || [];
            return {
                id: it.ticket_type_id ?? "none",
                label: it.ticket_type_name,
                rawValue: fallbackWeight,
                valueText: isRev ? formatMoneyShort(it.impacted_revenue || 0) : `${it.ticket_count || 0} ca`,
                ticketCount: it.ticket_count || 0,
                impactedRev: it.impacted_revenue || 0,
                recoveryRate: it.recovery_rate_pct,
                canDrill: byBranch.length > 0,
                ...style,
            };
        });
        return buildTreemapTiles(mapped, W, H, 6);
    }

    get treemapDrillTiles() {
        const item = this.drillCauseItem;
        if (!item) return [];
        const W = this.state.tmWidth || 620;
        const H = this.state.tmHeight || 356;
        const isRev = this.state.causeMode === "rev";
        const mapped = (item.by_branch || []).map((br, idx) => {
            const rawVal = isRev ? Number(br.impacted_revenue || 0) : Number(br.ticket_count || 0);
            const fallbackWeight = isRev ? (rawVal > 0 ? rawVal : Number(br.ticket_count || 1) * 0.01) : rawVal;
            const style = this._styleForTreemapItem(br.recovery_rate_pct, idx);
            return {
                id: `br_${br.branch_id ?? idx}`,
                branchId: br.branch_id,
                label: br.branch_name,
                rawValue: fallbackWeight,
                valueText: isRev ? formatMoneyShort(br.impacted_revenue || 0) : `${br.ticket_count || 0} ca`,
                ticketCount: br.ticket_count || 0,
                impactedRev: br.impacted_revenue || 0,
                recoveryRate: br.recovery_rate_pct,
                ...style,
            };
        });
        return buildTreemapTiles(mapped, W, H, 6);
    }

    enterTreemapDrill(tile) {
        if (!tile.canDrill) return;
        this._applyTreemapHover(null);
        this.hideTooltip();
        this.state.drillOrigin = `${tile.cxPct.toFixed(1)}% ${tile.cyPct.toFixed(1)}%`;
        this.state.drillCauseId = tile.id;
    }

    exitTreemapDrill() {
        this._applyTreemapHover(null);
        this.hideTooltip();
        this.state.drillCauseId = null;
    }

    get channelsView() {
        const g04 = this.state.data?.pillar_4_governance?.g04_channels_ltv;
        if (!g04) return [];
        if (this.state.channelTab === "acq") {
            const arr = g04.acquisition_channels || [];
            const maxLtv = Math.max(...arr.map((r) => Number(r.avg_ltv || 0)), 1);
            return arr.map((r, i) => ({
                key: `acq_${r.source}_${i}`,
                label: mapAcqSource(r.source),
                primaryText: `${formatMoneyShort(r.avg_ltv || 0)} LTV`,
                barPct: clamp((Number(r.avg_ltv || 0) / maxLtv) * 100, r.avg_ltv > 0 ? 5 : 0, 100),
                color: TIER_COLORS[i % TIER_COLORS.length],
                metaText: `${r.new_customers || 0} khách mới · Quay lại ${formatVnNumber(r.repeat_rate_pct || 0, 1)}%`,
            }));
        }
        const arr = g04.survey_channels || [];
        return arr.map((r, i) => ({
            key: `srv_${r.source}_${i}`,
            label: mapSurveySource(r.source),
            primaryText: `${formatVnNumber(r.csat_avg || 0, 2)}★`,
            barPct: clamp(Number(r.share_pct || 0), r.completed_count > 0 ? 4 : 0, 100),
            color: Number(r.csat_avg || 0) >= 4.2 ? "#059669" : Number(r.csat_avg || 0) >= 3.5 ? "#D97706" : "#DC2626",
            metaText: `${r.completed_count || 0} phản hồi (${formatVnNumber(r.share_pct || 0, 1)}%) · NPS ${r.nps > 0 ? "+" : ""}${formatVnNumber(r.nps || 0, 1)}`,
        }));
    }

    // =========================================================================
    // 60FPS Flow Canvas Engine (Proportional Pipes, Zero-Rerender Direct-DOM Hover)
    // =========================================================================
    _applyFlowHover(key) {
        if (this._hoveredFlowNode === key) return;
        this._hoveredFlowNode = key;
        this._hoveredFlowLaneSet = key ? new Set(FLOW_GROUPS[key] || []) : null;
        const stage = this.flowStageRef.el;
        if (!stage) return;
        const nodes = stage.querySelectorAll(".flow-node[data-flow-node]");
        if (!key) {
            for (let i = 0; i < nodes.length; i++) {
                nodes[i].classList.remove("hi", "dim");
            }
            return;
        }
        const rel = RELATED_NODES[key] || [key];
        for (let i = 0; i < nodes.length; i++) {
            const el = nodes[i];
            const isHi = rel.includes(el.dataset.flowNode);
            el.classList.toggle("hi", isHi);
            el.classList.toggle("dim", !isHi);
        }
    }

    _showTooltip(title, lines, ev) {
        const el = this.tooltipRef.el;
        const titleEl = this.tooltipTitleRef.el;
        const bodyEl = this.tooltipBodyRef.el;
        if (!el) return;
        if (titleEl) titleEl.textContent = title || "";
        if (bodyEl) {
            bodyEl.textContent = "";
            if (lines && lines.length) {
                for (let i = 0; i < lines.length; i++) {
                    const row = document.createElement("div");
                    row.textContent = lines[i];
                    bodyEl.appendChild(row);
                }
            }
        }
        this._tipVisible = true;
        this._positionTooltip(ev);
        el.classList.add("show");
    }

    _positionTooltip(ev) {
        if (!ev) return;
        this._tipX = Math.min(ev.clientX + 14, window.innerWidth - 290);
        this._tipY = Math.min(ev.clientY + 14, window.innerHeight - 130);
        if (this._tipRafId) return;
        this._tipRafId = requestAnimationFrame(() => {
            this._tipRafId = null;
            const el = this.tooltipRef.el;
            if (el) {
                el.style.transform = `translate3d(${this._tipX}px, ${this._tipY}px, 0)`;
            }
        });
    }

    onFlowNodeEnter(key, ev, causeMeta = null) {
        this._applyFlowHover(key);
        let tip = NODE_TIPS[key];
        if (!tip && causeMeta) {
            tip = {
                title: causeMeta.name,
                lines: [
                    `Giá trị ảnh hưởng: ${causeMeta.valShort}`,
                    causeMeta.sub,
                ],
            };
        }
        if (tip) {
            this._showTooltip(tip.title, tip.lines, ev);
        }
    }

    onFlowNodeLeave() {
        this._applyFlowHover(null);
        this.hideTooltip();
    }

    _anchorEdge(el, stageRect, side) {
        if (!el) return null;
        const r = el.getBoundingClientRect();
        if (side === "top") {
            return { x: r.left + r.width / 2 - stageRect.left, y: r.top - stageRect.top };
        }
        if (side === "bottom") {
            return { x: r.left + r.width / 2 - stageRect.left, y: r.bottom - stageRect.top };
        }
        return {
            x: (side === "left" ? r.left : r.right) - stageRect.left,
            y: r.top + r.height / 2 - stageRect.top,
        };
    }

    _syncFlowCanvas() {
        const stage = this.flowStageRef.el;
        const canvas = this.flowCanvasRef.el;
        if (!stage || !canvas) return;
        const rect = stage.getBoundingClientRect();
        if (rect.width < 20 || rect.height < 20) return;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        this._flowW = rect.width;
        this._flowH = rect.height;
        canvas.width = Math.round(rect.width * dpr);
        canvas.height = Math.round(rect.height * dpr);
        const ctx = canvas.getContext("2d");
        if (ctx) {
            ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        }
        this._rebuildFlowLanes();
    }

    _rebuildFlowLanes() {
        const stage = this.flowStageRef.el;
        if (!stage || !this.state.data) {
            this._flowLanes = [];
            return;
        }
        const stageRect = stage.getBoundingClientRect();
        if (stageRect.width < 20 || stageRect.height < 20) return;

        const mttr = Number(this.state.data.pillar_3_cx_recovery.x03_sla_and_mttr.mttr_hours.current || 3.0);
        const speedFactor = clamp(3.0 / Math.max(mttr, 0.5), 0.36, 1.32);
        const lanes = [];
        const mkCurve = (id, p0, p3, color, width, count, speed, dashed = false) => {
            if (!p0 || !p3) return;
            const dx = Math.max(30, (p3.x - p0.x) * 0.48);
            lanes.push({
                id,
                p0,
                p1: { x: p0.x + dx, y: p0.y },
                p2: { x: p3.x - dx, y: p3.y },
                p3,
                color,
                width,
                count,
                speed,
                dashed,
            });
        };

        if (!this.state.flowXray) {
            const b01 = this.state.data.pillar_1_pos.b01_net_revenue;
            const netRev = Math.max(Number(b01.total.current || 0), 1);
            const memPct = Number(b01.breakdown.member_revenue || 0) / netRev;
            const walkPct = Number(b01.breakdown.walkin_revenue || 0) / netRev;
            const corpPct = Number(b01.breakdown.b2b_revenue || 0) / netRev;

            const pMemR = this._anchorEdge(this.fnMemRef.el, stageRect, "right");
            const pWalkR = this._anchorEdge(this.fnWalkRef.el, stageRect, "right");
            const pCorpR = this._anchorEdge(this.fnCorpRef.el, stageRect, "right");
            const pHubL = this._anchorEdge(this.fnHubRef.el, stageRect, "left");
            const pHubR = this._anchorEdge(this.fnHubRef.el, stageRect, "right");
            const pHubB = this._anchorEdge(this.fnHubRef.el, stageRect, "bottom");
            const pLeakT = this._anchorEdge(this.fnLeakRef.el, stageRect, "top");
            const pLeakR = this._anchorEdge(this.fnLeakRef.el, stageRect, "right");
            const pNetL = this._anchorEdge(this.fnNetRef.el, stageRect, "left");
            const pSavedL = this._anchorEdge(this.fnSavedRef.el, stageRect, "left");
            const pLostL = this._anchorEdge(this.fnLostRef.el, stageRect, "left");

            if (pHubL && pHubR && pLeakR) {
                mkCurve("mem_hub", pMemR, { x: pHubL.x, y: pHubL.y - 12 }, "#0D9488", Math.max(8, memPct * 20), 11, 0.0052);
                mkCurve("walk_hub", pWalkR, { x: pHubL.x, y: pHubL.y + 2 }, "#64748B", Math.max(5, walkPct * 20), 8, 0.0044);
                mkCurve("corp_hub", pCorpR, { x: pHubL.x, y: pHubL.y + 15 }, "#2563EB", Math.max(4, corpPct * 20), 6, 0.0038);
                mkCurve("hub_net", pHubR, pNetL, "#0F766E", 17, 12, 0.0054);
                if (pHubB && pLeakT) {
                    lanes.push({
                        id: "hub_leak",
                        color: "#EA580C",
                        width: 8,
                        count: 7,
                        speed: 0.0058 * speedFactor,
                        dashed: false,
                        p0: pHubB,
                        p1: { x: pHubB.x, y: pHubB.y + 10 },
                        p2: { x: pLeakT.x, y: pLeakT.y - 10 },
                        p3: pLeakT,
                    });
                }
                mkCurve("leak_saved", { x: pLeakR.x, y: pLeakR.y - 6 }, pSavedL, "#059669", this.state.recoveryWindow === 60 ? 14 : 10, 14, 0.0062 * speedFactor);
                mkCurve("leak_lost", { x: pLeakR.x, y: pLeakR.y + 9 }, pLostL, "#DC2626", 5, 4, 0.0034 * speedFactor, true);
            }
        } else {
            const pHubL = this._anchorEdge(this.xrHubRef.el, stageRect, "left");
            const pHubR = this._anchorEdge(this.xrHubRef.el, stageRect, "right");
            const pSavL = this._anchorEdge(this.xrSavedRef.el, stageRect, "left");
            const pLostL = this._anchorEdge(this.xrLostRef.el, stageRect, "left");
            const causeNodes = stage.querySelectorAll("[data-xr]");
            const palette = ["#DC2626", "#D97706", "#059669"];
            const widths = [14, 11, 8];
            const counts = [11, 9, 7];
            const offsets = [-10, 2, 13];
            const speeds = [0.0036, 0.0050, 0.0068];
            if (pHubL) {
                causeNodes.forEach((node, idx) => {
                    const pR = this._anchorEdge(node, stageRect, "right");
                    mkCurve(
                        `xr_${idx}_hub`,
                        pR,
                        { x: pHubL.x, y: pHubL.y + (offsets[idx] ?? 0) },
                        palette[idx % 3],
                        widths[idx] || 8,
                        counts[idx] || 7,
                        (speeds[idx] || 0.005) * speedFactor
                    );
                });
            }
            if (pHubR) {
                mkCurve("xr_hub_saved", { x: pHubR.x, y: pHubR.y - 7 }, pSavL, "#059669", this.state.recoveryWindow === 60 ? 17 : 13, 14, 0.0060 * speedFactor);
                mkCurve("xr_hub_lost", { x: pHubR.x, y: pHubR.y + 9 }, pLostL, "#DC2626", 8, 6, 0.0034 * speedFactor, true);
            }
        }

        const laneSig = lanes
            .map((l) => `${l.id}:${Math.round(l.p0.x)},${Math.round(l.p0.y)},${Math.round(l.p3.x)},${Math.round(l.p3.y)},${Math.round(l.width)}`)
            .join("|");
        this._flowLanes = lanes;
        if (this._flowLaneSig !== laneSig) {
            this._flowLaneSig = laneSig;
            this._flowParticles = [];
            lanes.forEach((ln) => {
                for (let i = 0; i < ln.count; i++) {
                    this._flowParticles.push({
                        lane: ln,
                        t: Math.random(),
                        jitter: (Math.random() - 0.5) * 0.48,
                        r: 1.9 + Math.random() * 1.3,
                    });
                }
            });
        } else {
            // Keep existing particle positions while refreshing lane refs
            const laneMap = Object.create(null);
            for (const ln of lanes) laneMap[ln.id] = ln;
            for (const pt of this._flowParticles) {
                if (pt.lane && laneMap[pt.lane.id]) {
                    pt.lane = laneMap[pt.lane.id];
                }
            }
        }
    }

    _cubicPt(p0, p1, p2, p3, t) {
        const u = 1 - t;
        return {
            x: u * u * u * p0.x + 3 * u * u * t * p1.x + 3 * u * t * t * p2.x + t * t * t * p3.x,
            y: u * u * u * p0.y + 3 * u * u * t * p1.y + 3 * u * t * t * p2.y + t * t * t * p3.y,
        };
    }

    _startFlowLoop() {
        this._syncFlowCanvas();
        const step = () => {
            const canvas = this.flowCanvasRef.el;
            if (
                canvas &&
                this._flowLanes.length &&
                this._isFlowVisible &&
                !document.hidden &&
                this.showCustomersSection &&
                this._flowW > 0
            ) {
                const ctx = canvas.getContext("2d");
                if (ctx) {
                    ctx.clearRect(0, 0, this._flowW, this._flowH);
                    const activeSet = this._hoveredFlowLaneSet;
                    for (const ln of this._flowLanes) {
                        const hi = activeSet && activeSet.has(ln.id);
                        const dim = activeSet && !hi;
                        ctx.save();
                        ctx.beginPath();
                        ctx.moveTo(ln.p0.x, ln.p0.y);
                        ctx.bezierCurveTo(ln.p1.x, ln.p1.y, ln.p2.x, ln.p2.y, ln.p3.x, ln.p3.y);
                        if (ln.dashed) ctx.setLineDash([5, 5]);
                        ctx.lineWidth = hi ? ln.width + 2.5 : ln.width;
                        ctx.lineCap = "round";
                        ctx.strokeStyle = ln.color;
                        ctx.globalAlpha = dim ? 0.07 : hi ? 0.36 : 0.18;
                        ctx.stroke();
                        ctx.restore();
                    }
                    for (const pt of this._flowParticles) {
                        const ln = pt.lane;
                        if (!ln) continue;
                        pt.t += ln.speed;
                        if (pt.t > 1) pt.t -= 1;
                        const pos = this._cubicPt(ln.p0, ln.p1, ln.p2, ln.p3, pt.t);
                        const hi = activeSet && activeSet.has(ln.id);
                        const dim = activeSet && !hi;
                        ctx.beginPath();
                        ctx.arc(pos.x, pos.y + pt.jitter * ln.width * 0.34, hi ? pt.r + 0.6 : pt.r, 0, Math.PI * 2);
                        ctx.fillStyle = ln.color;
                        ctx.globalAlpha = dim ? 0.08 : hi ? 1.0 : 0.85;
                        ctx.fill();
                    }
                    ctx.globalAlpha = 1;
                }
            }
            this._flowRafId = requestAnimationFrame(step);
        };
        this._flowRafId = requestAnimationFrame(step);
    }

    // =========================================================================
    // Tooltip, Drawer, Real Odoo Action Drill-down & Command Palette
    // =========================================================================
    _applyBranchHover(branchId) {
        if (this._hoverBranchId === branchId) return;
        this._hoverBranchId = branchId;
        const wrap = this.matrixWrapRef.el;
        if (!wrap) return;
        const dots = wrap.querySelectorAll("g.callout-g[data-branch-id]");
        const rows = wrap.querySelectorAll("tr.lb-row[data-branch-id]");
        if (branchId === null) {
            for (let i = 0; i < dots.length; i++) dots[i].classList.remove("hi", "dim");
            for (let i = 0; i < rows.length; i++) rows[i].classList.remove("hover-hi", "dim");
            return;
        }
        const target = String(branchId);
        for (let i = 0; i < dots.length; i++) {
            const match = dots[i].dataset.branchId === target;
            dots[i].classList.toggle("hi", match);
            dots[i].classList.toggle("dim", !match);
        }
        for (let i = 0; i < rows.length; i++) {
            const match = rows[i].dataset.branchId === target;
            rows[i].classList.toggle("hover-hi", match);
            rows[i].classList.toggle("dim", !match);
        }
    }

    _applyTreemapHover(tileId) {
        if (this._hoverTmId === tileId) return;
        this._hoverTmId = tileId;
        const activeLayer = this.state.drillCauseId === null ? this.tmMainLayerRef.el : this.tmDrillLayerRef.el;
        const otherLayer = this.state.drillCauseId === null ? this.tmDrillLayerRef.el : this.tmMainLayerRef.el;
        if (otherLayer) {
            otherLayer.classList.remove("has-focus");
            const prevTiles = otherLayer.querySelectorAll(".tm-tile.is-focus");
            for (let i = 0; i < prevTiles.length; i++) prevTiles[i].classList.remove("is-focus");
        }
        if (!activeLayer) return;
        if (tileId === null) {
            activeLayer.classList.remove("has-focus");
            const prevTiles = activeLayer.querySelectorAll(".tm-tile.is-focus");
            for (let i = 0; i < prevTiles.length; i++) prevTiles[i].classList.remove("is-focus");
            return;
        }
        activeLayer.classList.add("has-focus");
        const target = String(tileId);
        const tiles = activeLayer.querySelectorAll(".tm-tile[data-tm-id]");
        for (let i = 0; i < tiles.length; i++) {
            tiles[i].classList.toggle("is-focus", tiles[i].dataset.tmId === target);
        }
    }

    onBranchHover(item, ev) {
        this._applyBranchHover(item.branch_id);
        this._showTooltip(
            `${item.branch_name} (${item.branch_code})`,
            [
                `Điểm KD: ${formatVnNumber(item.biz ?? item.business_score, 1)} · CX: ${formatVnNumber(item.cx ?? item.cx_score, 1)}`,
                `Doanh thu thuần: ${formatMoneyFull(item.components.net_revenue)}`,
                `CSAT: ${formatVnNumber(item.components.csat_avg, 2)}★ · SLA: ${formatPct(item.components.sla_compliance_pct, 1)}`,
                `Thu hồi: ${formatPct(item.components.recovery_rate_pct, 1)} · NPS: ${formatVnNumber(item.components.nps, 1)}`,
            ],
            ev
        );
    }

    onBranchLeave() {
        this._applyBranchHover(null);
        this.hideTooltip();
    }

    onTreemapHover(tile, ev) {
        this._applyTreemapHover(tile.id);
        const lines = [
            `Số phiếu: ${tile.ticketCount} ca`,
            `Giá trị hóa đơn ảnh hưởng: ${formatMoneyFull(tile.impactedRev)}`,
        ];
        if (tile.hasSplit) {
            lines.push(`Tỷ lệ thu hồi: ${tile.savePct}% · Thất thoát: ${tile.lossPct}%`);
        }
        if (tile.canDrill) {
            lines.push("Bấm để phóng to theo chi nhánh");
        }
        this._showTooltip(tile.label, lines, ev);
    }

    moveTooltip(ev) {
        if (!this._tipVisible) return;
        this._positionTooltip(ev);
    }

    hideTooltip() {
        this._tipVisible = false;
        if (this._tipRafId) {
            cancelAnimationFrame(this._tipRafId);
            this._tipRafId = null;
        }
        if (this.tooltipRef.el) {
            this.tooltipRef.el.classList.remove("show");
        }
        if (this._hoverTmId !== null) {
            this._applyTreemapHover(null);
        }
    }

    openDrawer(kind) {
        this.state.drawer = { kind };
    }

    openExceptionDrawer(ex) {
        this.state.drawer = { kind: "exception", ex };
    }

    closeDrawer() {
        this.state.drawer = null;
    }

    get drawerView() {
        const dr = this.state.drawer;
        const d = this.state.data;
        if (!dr || !d) return { title: "Chi tiết", summary: "", kv: [], actionConfig: null, actionLabel: "" };

        if (dr.kind === "exception" && dr.ex) {
            return {
                title: dr.ex.label,
                summary: dr.ex.desc,
                kv: [
                    { k: "Số lượng hiện tại", v: `${dr.ex.count} mục` },
                    { k: "Phạm vi", v: this.activeBranchLabel },
                ],
                actionConfig: dr.ex.actionConfig,
                actionLabel: dr.ex.actionLabel,
            };
        }
        if (dr.kind === "speed") {
            const x03 = d.pillar_3_cx_recovery.x03_sla_and_mttr;
            return {
                title: "Chi Tiết Cam Kết SLA & Tốc Độ",
                summary: "Đo lường trên các phiếu đã đóng trong kỳ lọc.",
                kv: [
                    { k: "Tỷ lệ đúng hạn SLA", v: formatPct(x03.sla_compliance_pct.current, 1) },
                    { k: "Đúng hạn / Tổng đóng", v: `${x03.sla_on_time_count} / ${x03.sla_closed_total} phiếu` },
                    { k: "Thời gian xử lý TB (MTTR)", v: `${formatVnNumber(x03.mttr_hours.current, 1)} giờ` },
                    { k: "Thời gian tiếp nhận TB (MTTA)", v: `${formatVnNumber(x03.drilldown.mtta_minutes_avg, 1)} phút` },
                ],
                actionConfig: {
                    name: "Phiếu Chăm Sóc Khách Hàng",
                    type: "ir.actions.act_window",
                    res_model: "crm.fnb.ticket",
                    views: [[false, "list"], [false, "form"]],
                    domain: this.state.selectedBranchId ? [["branch_id", "=", this.state.selectedBranchId]] : [],
                },
                actionLabel: "Mở danh sách phiếu sự cố",
            };
        }
        if (dr.kind === "sentiment") {
            const x04 = d.pillar_3_cx_recovery.x04_recovery_and_revenue;
            const z = x04.drilldown_ds_ccre_zones || {};
            return {
                title: "Phân Bổ Tâm Lý & Thu Hồi Khách Hàng",
                summary: `Tổng hợp vùng rủi ro DS-CCRE và kết quả cứu vãn (cửa sổ ${this.state.recoveryWindow} ngày).`,
                kv: [
                    { k: "Tỷ lệ thu hồi", v: formatPct(x04.recovery_rate_pct.current, 1) },
                    { k: "Thành công / Cần cứu vãn", v: `${x04.recovered_ticket_count} / ${x04.recovery_needed_closed} phiếu` },
                    { k: "Từ chối / Không liên lạc được", v: `${x04.failed_ticket_count} / ${x04.unreachable_ticket_count} phiếu` },
                    { k: "Doanh thu thu hồi", v: formatMoneyFull(x04.recovered_revenue.current) },
                    { k: "Khách / Đơn quay lại", v: `${x04.recovered_partners_count} khách · ${x04.recovered_order_count} đơn` },
                    { k: "Vùng Rất hài lòng (SAFE)", v: `${z.ZONE_SAFE || 0}` },
                    { k: "Vùng Trung lập (NEUTRAL)", v: `${z.ZONE_NEUTRAL || 0}` },
                    { k: "Vùng Cần lưu tâm (WARNING)", v: `${z.ZONE_WARNING || 0}` },
                    { k: "Vùng Rủi ro (CRITICAL)", v: `${z.ZONE_CRITICAL || 0}` },
                ],
                actionConfig: {
                    name: "Phiếu Khảo Sát Đã Hoàn Tất",
                    type: "ir.actions.act_window",
                    res_model: "crm.fnb.survey.response",
                    views: [[false, "list"], [false, "form"]],
                    domain: this.state.selectedBranchId
                        ? [["state", "=", "completed"], ["branch_id", "=", this.state.selectedBranchId]]
                        : [["state", "=", "completed"]],
                },
                actionLabel: "Mở danh sách khảo sát",
            };
        }
        return { title: "Chi tiết", summary: "", kv: [], actionConfig: null, actionLabel: "" };
    }

    executeDrawerAction() {
        const cfg = this.drawerView.actionConfig;
        if (!cfg) return;
        this.closeDrawer();
        this.action.doAction(cfg);
    }

    openPalette() {
        this.state.paletteOpen = true;
        this.state.paletteQuery = "";
        setTimeout(() => this.palInputRef.el?.focus(), 40);
    }

    onPaletteBackdropClick(ev) {
        if (ev.target === ev.currentTarget) {
            this.state.paletteOpen = false;
        }
    }

    onPaletteInput(ev) {
        this.state.paletteQuery = ev.target.value || "";
    }

    get filteredPaletteCommands() {
        const q = (this.state.paletteQuery || "").trim().toLowerCase();
        const cmds = [
            { id: "sec_rev", label: "Doanh Thu Thuần & Biên Lãi", cat: "Chỉ số", run: () => this._jumpTo("secRevenue") },
            { id: "sec_aov", label: "Giá Trị TB / Đơn (AOV) & Hoàn Hủy", cat: "Chỉ số", run: () => this._jumpTo("secAov") },
            { id: "sec_brand", label: "Trải Nghiệm Khách Hàng (CSAT / NPS / SLA)", cat: "Chỉ số", run: () => this._jumpTo("secBrand") },
            { id: "sec_urgent", label: "Cảnh Báo Điều Hành Realtime", cat: "Quản trị", run: () => this._jumpTo("secUrgent") },
            { id: "sec_branches", label: "Bản Đồ 4 Góc & Bảng Xếp Hạng Chi Nhánh", cat: "Chi nhánh", run: () => this._jumpTo("secBranches") },
            { id: "sec_flow", label: "Dòng Chảy Doanh Thu 60FPS", cat: "Khách hàng", run: () => this._jumpTo("secFlowCard") },
            { id: "sec_causes", label: "Nguyên Nhân Thất Thoát (Treemap)", cat: "Phân tích", run: () => this._jumpTo("secCauses") },
            { id: "sec_ch", label: "Hiệu Quả Kênh Thu Hút & Khảo Sát", cat: "Phân tích", run: () => this._jumpTo("secChannels") },
            { id: "all_br", label: "Xem toàn chuỗi", cat: "Chi nhánh", run: () => this.selectBranch(null) },
            ...this.branchList.map((b) => ({
                id: `br_${b.branch_id}`,
                label: `Lọc: ${b.branch_name}`,
                cat: "Chi nhánh",
                run: () => this.selectBranch(b.branch_id),
            })),
        ];
        if (!q) return cmds;
        return cmds.filter((c) => c.label.toLowerCase().includes(q) || c.cat.toLowerCase().includes(q));
    }

    runPaletteCommand(cmd) {
        this.state.paletteOpen = false;
        cmd.run();
    }

    _jumpTo(elId) {
        if (this.state.lens !== "all") {
            this.setLens("all");
        }
        setTimeout(() => {
            const el = this.rootRef.el?.querySelector(`#${elId}`);
            if (!el) return;
            el.scrollIntoView({ behavior: "smooth", block: "center" });
            el.classList.remove("jump-ring");
            void el.offsetWidth;
            el.classList.add("jump-ring");
        }, 60);
    }
}

registry.category("actions").add("crm_fnb_customer_care.bod_executive_dashboard", FnbBodExecutiveDashboard);
