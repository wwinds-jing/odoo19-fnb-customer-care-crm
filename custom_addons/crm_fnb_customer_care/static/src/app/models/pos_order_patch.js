/** @odoo-module **/

import { PosOrder } from "@point_of_sale/app/models/pos_order";
import { patch } from "@web/core/utils/patch";

patch(PosOrder.prototype, {
    setup() {
        super.setup(...arguments);
        if (!this.fnb_qr_token) {
            // Khởi tạo token ngẫu nhiên URL-safe 24 ký tự
            const chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
            let token = "";
            for (let i = 0; i < 24; i++) {
                token += chars.charAt(Math.floor(Math.random() * chars.length));
            }
            this.fnb_qr_token = token;
        }
    },
    export_as_JSON() {
        const json = super.export_as_JSON(...arguments);
        const total = this.get_total_with_tax?.() ?? this.amount_total ?? 0;
        if (total <= 0 || this.is_refund) {
            json.fnb_qr_token = false;
        }
        return json;
    },
    _computeAllPrices(opts = {}) {
        // Phòng vệ an toàn nếu lines chưa được nạp đầy đủ trong vòng đời setup in-memory
        const safeOpts = { ...opts };
        safeOpts.lines = opts.lines || this.lines || [];
        return super._computeAllPrices(safeOpts);
    },
    getCashierName() {
        return this.user_id?.name || super.getCashierName?.() || "";
    },
});
