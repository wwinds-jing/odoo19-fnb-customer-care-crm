/** @odoo-module **/

import { ReceiptScreen } from "@point_of_sale/app/screens/receipt_screen/receipt_screen";
import { patch } from "@web/core/utils/patch";
import { isValidEmail } from "@point_of_sale/utils";

patch(ReceiptScreen.prototype, {
    /**
     * Bắt sự kiện gõ phím trực tiếp trên ô nhập email để cập nhật reactive ngay tức thì.
     */
    onEmailInput(ev) {
        this.state.email = (ev.target.value || "").trim();
    },

    /**
     * Hỗ trợ thu ngân bấm phím Enter để gửi hóa đơn ngay mà không cần dùng chuột.
     */
    onEmailKeydown(ev) {
        if (ev.key === "Enter") {
            ev.preventDefault();
            this.actionSendReceiptOnEmail();
        }
    },

    get isValidEmail() {
        const email = (this.state.email || "").trim();
        return isValidEmail(email);
    },

    /**
     * Kích hoạt gửi hóa đơn qua email ngay lập tức ở lần bấm đầu tiên.
     * Chủ động đọc giá trị từ input DOM nếu state chưa kịp hoàn tất microtask flush.
     */
    actionSendReceiptOnEmail() {
        const inputEl = typeof document !== "undefined" ? document.querySelector(".send-receipt-email-input") : null;
        if (inputEl && inputEl.value) {
            this.state.email = inputEl.value.trim();
        }
        const email = (this.state.email || "").trim();

        if (!isValidEmail(email)) {
            if (inputEl) {
                inputEl.focus();
            }
            return;
        }

        this.sendReceipt.call({
            action: "action_send_receipt",
            destination: email,
            name: "Email",
        });
    },
});

