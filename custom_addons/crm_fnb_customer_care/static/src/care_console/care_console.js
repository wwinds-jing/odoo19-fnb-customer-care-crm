/** @odoo-module **/

import { Component, useState, onWillStart, onMounted, onWillUnmount } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";

export class FnbCareConsole extends Component {
    static template = "crm_fnb_customer_care.FnbCareConsole";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.notification = useService("notification");

        const now = new Date();
        this.state = useState({
            isLoading: true,
            scale: "month", // 'month' | 'year' | 'list'
            targetYear: now.getFullYear(),
            targetMonth: now.getMonth() + 1,
            monthTitle: "",
            yearTitle: "",
            selectedBranchId: false,
            searchQuery: "",
            enabledCategories: [
                "birthday",
                "milestone",
                "near_promotion",
                "downgrade_warning",
            ],
            branches: [],
            categoriesMeta: [],
            weeksGrid: [],
            yearMonthsGrid: [],
            monthEventsList: [],
            totalMonthEvents: 0,
            totalYearEvents: 0,
            activePopupEvent: null,
            activeDayCell: null,
        });

        this._searchTimeout = null;
        this._onKeyDown = (ev) => {
            if (ev.key === "Escape") {
                if (this.state.activePopupEvent) {
                    this.state.activePopupEvent = null;
                } else if (this.state.activeDayCell) {
                    this.state.activeDayCell = null;
                }
            }
        };

        onWillStart(async () => {
            await this.loadCalendarData();
        });

        onMounted(() => {
            window.addEventListener("keydown", this._onKeyDown);
        });

        onWillUnmount(() => {
            window.removeEventListener("keydown", this._onKeyDown);
            if (this._searchTimeout) {
                clearTimeout(this._searchTimeout);
            }
        });
    }

    get hasActiveFilter() {
        const hasSearch = Boolean(this.state.searchQuery && this.state.searchQuery.trim() !== "");
        const hasBranchFilter = Boolean(this.state.selectedBranchId && this.state.branches.length > 1);
        const hasCategoryFilter = this.state.enabledCategories.length < 4;
        return hasSearch || hasBranchFilter || hasCategoryFilter;
    }

    get isCurrentPeriod() {
        const now = new Date();
        if (this.state.scale === "year") {
            return this.state.targetYear === now.getFullYear();
        }
        return (
            this.state.targetYear === now.getFullYear() &&
            this.state.targetMonth === now.getMonth() + 1
        );
    }

    getTierBadgeClass(tierTheme) {
        const map = {
            "bg-danger": "text-bg-danger",
            "bg-warning": "text-bg-warning text-dark",
            "bg-success": "text-bg-success",
            "bg-info": "text-bg-info text-dark",
            "bg-primary": "text-bg-primary",
            "bg-dark": "text-bg-dark",
        };
        return map[tierTheme] || "text-bg-secondary";
    }

    async loadCalendarData() {
        this.state.isLoading = true;
        try {
            const data = await this.orm.call(
                "crm.fnb.care.console",
                "get_care_calendar_data",
                [],
                {
                    year: this.state.targetYear,
                    month: this.state.targetMonth,
                    enabled_categories: this.state.enabledCategories,
                    branch_id: this.state.selectedBranchId || false,
                    search_query: this.state.searchQuery || "",
                }
            );

            if (data) {
                this.state.targetYear = data.target_year;
                this.state.targetMonth = data.target_month;
                this.state.monthTitle = data.month_title;
                this.state.yearTitle = data.year_title;
                this.state.branches = data.branches || [];
                this.state.selectedBranchId = data.selected_branch_id || false;
                this.state.categoriesMeta = data.categories_meta || [];
                this.state.weeksGrid = data.weeks_grid || [];
                this.state.yearMonthsGrid = data.year_months_grid || [];
                this.state.monthEventsList = data.month_events_list || [];
                this.state.totalMonthEvents = data.total_month_events || 0;
                this.state.totalYearEvents = data.total_year_events || 0;
            }
        } catch (err) {
            console.error("[F&B Care Calendar] Load Error:", err);
            this.notification.add("Không thể tải dữ liệu Lịch chăm sóc định kỳ.", {
                type: "danger",
            });
        } finally {
            this.state.isLoading = false;
        }
    }

    setScale(scale) {
        this.state.scale = scale;
    }

    async onGoToday() {
        const now = new Date();
        this.state.targetYear = now.getFullYear();
        this.state.targetMonth = now.getMonth() + 1;
        await this.loadCalendarData();
    }

    async onPrevPeriod() {
        if (this.state.scale === "year") {
            this.state.targetYear -= 1;
        } else {
            if (this.state.targetMonth === 1) {
                this.state.targetMonth = 12;
                this.state.targetYear -= 1;
            } else {
                this.state.targetMonth -= 1;
            }
        }
        await this.loadCalendarData();
    }

    async onNextPeriod() {
        if (this.state.scale === "year") {
            this.state.targetYear += 1;
        } else {
            if (this.state.targetMonth === 12) {
                this.state.targetMonth = 1;
                this.state.targetYear += 1;
            } else {
                this.state.targetMonth += 1;
            }
        }
        await this.loadCalendarData();
    }

    async toggleCategory(catCode) {
        const idx = this.state.enabledCategories.indexOf(catCode);
        if (idx >= 0) {
            this.state.enabledCategories.splice(idx, 1);
        } else {
            this.state.enabledCategories.push(catCode);
        }
        await this.loadCalendarData();
    }

    async onResetFilters() {
        this.state.selectedBranchId = false;
        this.state.searchQuery = "";
        this.state.enabledCategories = [
            "birthday",
            "milestone",
            "near_promotion",
            "downgrade_warning",
        ];
        await this.loadCalendarData();
    }

    async onBranchChange(ev) {
        const val = ev.target.value;
        this.state.selectedBranchId = val ? parseInt(val, 10) : false;
        await this.loadCalendarData();
    }

    onSearchInput(ev) {
        this.state.searchQuery = ev.target.value || "";
        if (this._searchTimeout) {
            clearTimeout(this._searchTimeout);
        }
        this._searchTimeout = setTimeout(() => {
            this.loadCalendarData();
        }, 300);
    }

    async onSelectMonthFromYear(monthNum) {
        this.state.targetMonth = monthNum;
        this.state.scale = "month";
        await this.loadCalendarData();
    }

    onClickMiniDay(mDay, monthNum) {
        if (!mDay.is_current_month) return;
        if (mDay.events && mDay.events.length === 1) {
            this.onOpenEventPopup(mDay.events[0]);
        } else if (mDay.events && mDay.events.length > 1) {
            this.state.activeDayCell = {
                day_num: mDay.day_num,
                month: monthNum,
                year: this.state.targetYear,
                events: mDay.events,
            };
        }
    }

    onDayCellDblClick(cell) {
        if (!cell) return;
        this.state.activeDayCell = cell;
    }

    onOpenEventPopup(ev) {
        this.state.activePopupEvent = ev;
    }

    onClosePopup() {
        this.state.activePopupEvent = null;
    }

    onOpenDayListPopup(cell) {
        this.state.activeDayCell = cell;
    }

    onCloseDayPopup() {
        this.state.activeDayCell = null;
    }

    onSelectEventFromDayPopup(ev) {
        this.state.activeDayCell = null;
        this.state.activePopupEvent = ev;
    }

    async onJumpToChatterLog(ev) {
        if (!ev || !ev.partner_id) return;
        try {
            // Đảm bảo thông báo tồn tại trong Log Chatter và lấy message_id chính xác
            const res = await this.orm.call(
                "crm.fnb.care.console",
                "get_or_ensure_chatter_message",
                [],
                {
                    partner_id: ev.partner_id,
                    category: ev.category,
                    summary_text: ev.summary,
                    date_display: ev.date_display,
                }
            );

            this.state.activePopupEvent = null;

            const iconMap = {
                birthday: "🎂",
                milestone: "🌟",
                near_promotion: "💎",
                downgrade_warning: "💡",
            };
            const targetKeyword = iconMap[ev.category] || ev.icon || "";

            this.notification.add(
                `Đang mở hồ sơ ${ev.customer_name} và cuộn trực tiếp tới thông báo [${ev.category_name}] (#${res?.message_id || ev.chatter_message_id}) ở Log Chatter...`,
                {
                    title: "🔗 Đi Tới Thông Báo Ở Log Chatter",
                    type: "info",
                }
            );

            await this.action.doAction({
                type: "ir.actions.act_window",
                res_model: "res.partner",
                res_id: ev.partner_id,
                views: [[false, "form"]],
                target: "current",
            });

            // Tự động tìm, cuộn và highlight thông báo tương ứng trong Log Chatter sau khi Form mở
            setTimeout(() => {
                const messages = document.querySelectorAll(".o-mail-Message");
                let targetEl = null;
                for (const msgEl of messages) {
                    const text = msgEl.innerText || "";
                    if (
                        (targetKeyword && text.includes(targetKeyword)) ||
                        text.toLowerCase().includes(ev.category_name.toLowerCase())
                    ) {
                        targetEl = msgEl;
                        break;
                    }
                }
                if (!targetEl && messages.length > 0) {
                    targetEl = messages[0];
                }
                if (targetEl) {
                    targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
                    targetEl.classList.add("fnb-chatter-target-highlight");
                }
            }, 650);
        } catch (err) {
            console.error(err);
            this.notification.add("Không thể mở hồ sơ khách hàng.", { type: "danger" });
        }
    }

    async onOpenRawChatterMessage(messageId) {
        if (!messageId) return;
        this.state.activePopupEvent = null;
        this.state.activeDayCell = null;
        await this.action.doAction({
            type: "ir.actions.act_window",
            name: `Chi Tiết Thông Báo Log Chatter #${messageId}`,
            res_model: "mail.message",
            res_id: messageId,
            views: [[false, "form"]],
            target: "new",
        });
    }
}

registry.category("actions").add("crm_fnb_care_console_action", FnbCareConsole);
