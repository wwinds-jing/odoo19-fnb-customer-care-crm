/** @odoo-module **/

import { Component } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

export class FnbResolutionChipsField extends Component {
    static template = "crm_fnb_customer_care.FnbResolutionChipsField";
    static props = {
        ...standardFieldProps,
    };

    get availableKeywords() {
        const raw = this.props.record.data.available_resolution_keywords;
        if (!raw) {
            return [];
        }
        try {
            const parsed = JSON.parse(raw);
            return Array.isArray(parsed) ? parsed : [];
        } catch {
            return [];
        }
    }

    get legacyNotes() {
        return (this.props.record.data.resolution_notes || "").trim();
    }

    get payload() {
        const raw = this.props.record.data[this.props.name];
        if (!raw) {
            return { tags: [] };
        }
        try {
            const parsed = JSON.parse(raw);
            return {
                tags: Array.isArray(parsed.tags) ? parsed.tags : [],
            };
        } catch {
            return { tags: [] };
        }
    }

    get hasLegacyOnlyNotes() {
        return !this.payload.tags.length && Boolean(this.legacyNotes);
    }

    async commitTags(nextTags) {
        const nextPayload = { tags: nextTags };
        const serialized = JSON.stringify(nextPayload);
        const composedNotes = nextTags.join("; ");
        await this.props.record.update({
            [this.props.name]: serialized,
            resolution_notes: composedNotes,
        });
    }

    isTagSelected(keyword) {
        return this.payload.tags.includes(keyword);
    }

    async onToggleTag(keyword) {
        if (this.props.readonly) {
            return;
        }
        const currentTags = this.payload.tags;
        const exists = currentTags.includes(keyword);
        const nextTags = exists
            ? currentTags.filter((t) => t !== keyword)
            : [...currentTags, keyword];
        await this.commitTags(nextTags);
    }
}

export const fnbResolutionChipsField = {
    component: FnbResolutionChipsField,
    supportedTypes: ["text"],
};

registry.category("fields").add("fnb_resolution_chips", fnbResolutionChipsField);
