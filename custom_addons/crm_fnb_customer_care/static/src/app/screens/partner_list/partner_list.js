/** @odoo-module **/

import { onMounted, useEffect } from "@odoo/owl";
import { PartnerList } from "@point_of_sale/app/screens/partner_list/partner_list";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { patch } from "@web/core/utils/patch";

patch(PartnerList.prototype, {
    setup() {
        super.setup(...arguments);
        this._lastServerQuery = "";

        onMounted(() => {
            // Reset bộ đếm offset khi mở lại popup Chọn khách hàng và đồng bộ realtime từ Server
            this.globalState.offsetBySearch = {};
            this.getNewPartners();
        });

        useEffect(
            (query) => {
                const trimmed = (query || "").trim();
                if (trimmed && trimmed !== this._lastServerQuery) {
                    this._lastServerQuery = trimmed;
                    this.globalState.offsetBySearch[query] = 0;
                    this.getNewPartners();
                } else if (!trimmed) {
                    this._lastServerQuery = "";
                }
            },
            () => [this.state.query]
        );
    },
    getPartners(partners) {
        // Lá chắn thép POS: Loại trừ Nhân viên nội bộ; chỉ cho phép Công ty nếu là Khách hàng F&B
        const validCustomers = partners.filter(
            (p) => (!p.is_company || p.is_fnb_customer) && !p.is_internal_user
        );
        return super.getPartners(validCustomers);
    },
    _getSearchFields(query) {
        const fields = super._getSearchFields(query);
        if (!fields.includes("fnb_customer_code")) {
            fields.push("fnb_customer_code");
        }
        if (!fields.includes("name") && !query.includes("@")) {
            fields.push("name");
        }
        return fields;
    },
});

patch(PosStore.prototype, {
    editPartnerContext(partner) {
        return {
            ...super.editPartnerContext(partner),
            default_is_fnb_customer: true,
        };
    },
    setPartnerToCurrentOrder(partner) {
        super.setPartnerToCurrentOrder(...arguments);
        if (partner && partner.fnb_vip_silent_care) {
            this.notification?.add(
                "Khách cần phục vụ chu đáo hôm nay. Lưu ý không nhắc lại phản hồi cũ.",
                {
                    title: "⭐ Lưu ý chăm sóc khách VIP",
                    type: "warning",
                }
            );
        }
    },
});

