/** @odoo-module **/

import { ControlButtons } from "@point_of_sale/app/screens/product_screen/control_buttons/control_buttons";
import { patch } from "@web/core/utils/patch";
import { QuickTicketPopup } from "@crm_fnb_customer_care/app/quick_ticket_popup/quick_ticket_popup";

patch(ControlButtons.prototype, {
    clickQuickTicket() {
        this.dialog.add(QuickTicketPopup, {
            partner: this.partner,
            posConfigId: this.pos.config.id,
            posSessionId: this.pos.session.id,
        });
    },
});

