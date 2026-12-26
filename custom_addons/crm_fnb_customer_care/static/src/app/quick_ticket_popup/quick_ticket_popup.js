/** @odoo-module **/

import { Component, useState, onWillStart } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";
import { useService } from "@web/core/utils/hooks";
import { usePos } from "@point_of_sale/app/hooks/pos_hook";
import { _t } from "@web/core/l10n/translation";

export class QuickTicketPopup extends Component {
    static template = "crm_fnb_customer_care.QuickTicketPopup";
    static components = { Dialog };
    static props = {
        close: { type: Function },
        partner: { type: [Object, Boolean], optional: true },
        posConfigId: { type: Number, optional: true },
        posSessionId: { type: Number, optional: true },
        order: { type: [Object, Boolean], optional: true },
        posOrderId: { type: [Number, Boolean], optional: true },
        posOrderRef: { type: [String, Boolean], optional: true },
        orderLinesSummary: { type: [String, Boolean], optional: true },
        orderTotal: { type: [Number, String, Boolean], optional: true },
        isRefund: { type: Boolean, optional: true },
    };

    setup() {
        this.pos = usePos();
        this.orm = useService("orm");
        this.notification = useService("notification");

        const activePartner = this.props.partner || this.props.order?.getPartner?.() || this.pos.getOrder()?.getPartner() || null;
        const posOrderRef = this.props.posOrderRef || this.props.order?.pos_reference || this.props.order?.name || "";
        const orderTotal = this.props.orderTotal || (this.props.order?.get_total_with_tax ? this.props.order.get_total_with_tax() : "");
        const isRefund = Boolean(this.props.isRefund);

        let initialDescription = "";
        if (isRefund) {
            initialDescription = `Hóa đơn Hoàn tiền: ${posOrderRef} (Số tiền hoàn: ${orderTotal})`;
            if (this.props.orderLinesSummary) {
                initialDescription += `\nMón ăn hoàn trả: ${this.props.orderLinesSummary}`;
            }
            initialDescription += `\nLý do hoàn tiền / Khiếu nại từ khách hàng: `;
        } else if (posOrderRef) {
            initialDescription = `Đơn hàng POS: ${posOrderRef}`;
            if (this.props.orderLinesSummary) {
                initialDescription += `\nMón ăn trong đơn: ${this.props.orderLinesSummary}`;
            }
            initialDescription += `\nSự cố phát sinh: `;
        }

        this.state = useState({
            name: "",
            ticket_type_id: "",
            priority: "0",
            description: initialDescription,
            isSubmitting: false,
            ticketTypes: [],
            currentPartner: activePartner,
            isVip: false,
            tierName: activePartner?.fnb_customer_segment_name || "",
            tierTheme: activePartner?.tier_ribbon_theme || "",
            branchName: "",
            branchId: false,
            posOrderRef: posOrderRef,
            orderTotal: orderTotal,
            isRefund: isRefund,
            posOrderId: this.props.posOrderId || this.props.order?.id || this.props.order?.backendId || false,
        });

        onWillStart(async () => {
            await this.loadInitialData();
        });
    }

    async loadInitialData() {
        try {
            const partnerId = this.state.currentPartner ? this.state.currentPartner.id : false;
            const data = await this.orm.call("crm.fnb.ticket", "get_pos_quick_ticket_data", [], {
                pos_config_id: this.props.posConfigId || this.pos.config.id,
                partner_id: partnerId,
            });

            this.state.ticketTypes = data.ticket_types || [];
            if (this.state.ticketTypes.length > 0 && !this.state.ticket_type_id) {
                this.state.ticket_type_id = this.state.ticketTypes[0].id.toString();
            }

            if (data.branch) {
                this.state.branchId = data.branch.id;
                this.state.branchName = data.branch.name;
            }

            if (data.partner_info) {
                this.state.isVip = data.partner_info.is_vip;
                this.state.tierName = data.partner_info.tier_name || this.state.tierName;
                this.state.tierTheme = data.partner_info.tier_ribbon_theme || this.state.tierTheme;
                if (data.partner_info.is_vip) {
                    this.state.priority = "3"; // Hạng cao nhất tự động ưu tiên Khẩn cấp
                }
            }
        } catch (error) {
            console.error("Error loading quick ticket data in POS:", error);
            this.notification.add(_t("Không thể tải cấu hình sự cố từ máy chủ!"), { type: "danger" });
        }
    }

    get isValid() {
        return this.state.name.trim().length > 0 && Boolean(this.state.ticket_type_id);
    }

    onInputKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            ev.stopPropagation();
            if (this.isValid && !this.state.isSubmitting) {
                this.confirm();
            }
        }
    }

    async confirm(ev) {
        if (ev) {
            ev.preventDefault?.();
            ev.stopPropagation?.();
        }
        if (!this.isValid || this.state.isSubmitting) {
            return;
        }
        this.state.isSubmitting = true;
        try {
            const payload = {
                name: this.state.name.trim(),
                ticket_type_id: parseInt(this.state.ticket_type_id),
                priority: this.state.priority,
                description: this.state.description.trim(),
                partner_id: this.state.currentPartner ? this.state.currentPartner.id : false,
                pos_config_id: this.props.posConfigId || this.pos.config.id,
                pos_session_id: this.props.posSessionId || this.pos.session.id,
                branch_id: this.state.branchId || false,
                pos_order_id: this.state.posOrderId || false,
                pos_reference: this.state.posOrderRef || false,
            };

            const result = await this.orm.call("crm.fnb.ticket", "create_ticket_from_pos", [payload]);

            if (result && result.success) {
                this.notification.add(
                    _t("Đã gửi sự cố thành công! Vé đã được tự động chuyển tới CSKH (%s) giám sát.", result.cskh_name),
                    {
                        type: "success",
                        sticky: false,
                    }
                );
                this.props.close();
            }
        } catch (error) {
            console.error("Error creating ticket from POS:", error);
            const errorMsg = error?.data?.message || error?.message || _t("Có lỗi xảy ra khi tạo ticket sự cố!");
            this.notification.add(errorMsg, { type: "danger" });
        } finally {
            this.state.isSubmitting = false;
        }
    }

    cancel() {
        this.props.close();
    }
}
