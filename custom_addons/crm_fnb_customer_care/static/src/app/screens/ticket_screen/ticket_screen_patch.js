/** @odoo-module **/

import { TicketScreen } from "@point_of_sale/app/screens/ticket_screen/ticket_screen";
import { patch } from "@web/core/utils/patch";
import { QuickTicketPopup } from "@crm_fnb_customer_care/app/quick_ticket_popup/quick_ticket_popup";

patch(TicketScreen.prototype, {
    clickQuickTicketFromTicketScreen() {
        const order = this.getSelectedOrder();
        if (!order) {
            return;
        }

        const partner = order.getPartner ? order.getPartner() : (order.partner_id || null);
        const posOrderId = order.id || order.backendId || false;
        const posOrderRef = order.pos_reference || order.name || order.tracking_number || "";

        // Trích xuất danh sách món ăn từ đơn hàng đã thanh toán
        const lines = order.getOrderlines ? order.getOrderlines() : (order.lines || []);
        const itemSummaries = [];
        for (const line of lines) {
            const productName = line.get_full_product_name ? line.get_full_product_name() : (line.product_id?.display_name || line.product_name || "Món");
            const qty = line.qty || (line.get_quantity ? line.get_quantity() : 1);
            itemSummaries.push(`${qty}x ${productName}`);
        }
        const orderLinesSummary = itemSummaries.join(", ");
        const orderTotal = order.get_total_with_tax ? order.get_total_with_tax() : (order.amount_total || "");
        const isRefund = Boolean(order.is_refund || (order.get_total_with_tax && order.get_total_with_tax() < 0) || (order.amount_total < 0));

        this.dialog.add(QuickTicketPopup, {
            partner: partner,
            posConfigId: this.pos.config.id,
            posSessionId: this.pos.session.id,
            order: order,
            posOrderId: posOrderId,
            posOrderRef: posOrderRef,
            orderLinesSummary: orderLinesSummary,
            orderTotal: orderTotal,
            isRefund: isRefund,
        });
    },
});
