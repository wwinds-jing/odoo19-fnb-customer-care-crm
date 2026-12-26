/** @odoo-module **/

import { OrderReceipt } from "@point_of_sale/app/screens/receipt_screen/receipt/order_receipt";
import { patch } from "@web/core/utils/patch";
import { generateQRCodeDataUrl } from "@point_of_sale/utils";

patch(OrderReceipt.prototype, {
    get fnbSurveyQrUrl() {
        // Tuyệt đối không in mã QR khảo sát cho đơn hoàn tiền hoặc đơn 0 đồng
        const total = this.order.get_total_with_tax?.() ?? this.order.amount_total ?? 0;
        if (total <= 0) {
            return false;
        }
        if (this.order.is_refund || this.order.refund_order_ids?.length > 0 || this.order.refunded_order_ids?.length > 0) {
            return false;
        }
        const baseUrl = this.order.config?._base_url || window.location.origin;
        const token = this.order.fnb_qr_token;
        return token ? `${baseUrl}/fnb/qr/bill/${token}` : false;
    },
    get fnbSurveyQrCode() {
        const url = this.fnbSurveyQrUrl;
        return url ? generateQRCodeDataUrl(url) : false;
    },
});

