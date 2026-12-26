/** @odoo-module **/

import { Navbar } from "@point_of_sale/app/components/navbar/navbar";
import { patch } from "@web/core/utils/patch";
import { QuickTicketPopup } from "@crm_fnb_customer_care/app/quick_ticket_popup/quick_ticket_popup";

patch(Navbar.prototype, {
    clickQuickTicket() {
        this.dialog.add(QuickTicketPopup, {
            partner: this.pos.getOrder()?.getPartner(),
            posConfigId: this.pos.config.id,
            posSessionId: this.pos.session.id,
        });
    },
});

