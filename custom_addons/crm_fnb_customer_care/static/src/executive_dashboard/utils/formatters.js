/** @odoo-module **/

export function formatVnNumber(val, decimals = 0) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) {
        return "—";
    }
    return Number(val).toLocaleString("vi-VN", {
        minimumFractionDigits: decimals,
        maximumFractionDigits: decimals,
    });
}

export function formatMoneyParts(vnd) {
    if (vnd === null || vnd === undefined || Number.isNaN(Number(vnd))) {
        return { numStr: "—", unitStr: "đ", scale: 1 };
    }
    const n = Number(vnd);
    const abs = Math.abs(n);
    if (abs >= 1e9) {
        return { numStr: formatVnNumber(n / 1e9, 2), unitStr: "Tỷ đ", scale: 1e9 };
    }
    if (abs >= 1e6) {
        return { numStr: formatVnNumber(n / 1e6, abs >= 1e8 ? 1 : 2), unitStr: "Tr đ", scale: 1e6 };
    }
    if (abs >= 1e3) {
        return { numStr: formatVnNumber(n / 1e3, abs >= 1e5 ? 0 : 1), unitStr: "k đ", scale: 1e3 };
    }
    return { numStr: formatVnNumber(n, 0), unitStr: "đ", scale: 1 };
}

export function formatMoneyShort(vnd) {
    if (vnd === null || vnd === undefined || Number.isNaN(Number(vnd))) {
        return "—";
    }
    const { numStr, unitStr } = formatMoneyParts(vnd);
    return `${numStr} ${unitStr}`;
}

export function formatMoneyFull(vnd) {
    if (vnd === null || vnd === undefined || Number.isNaN(Number(vnd))) {
        return "—";
    }
    return `${formatVnNumber(Math.round(Number(vnd)), 0)} VNĐ`;
}

export function formatPct(val, decimals = 1) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) {
        return "—";
    }
    return `${formatVnNumber(val, decimals)}%`;
}

export function formatSignedPct(val, decimals = 1) {
    if (val === null || val === undefined || Number.isNaN(Number(val))) {
        return "—";
    }
    const n = Number(val);
    const arrow = n >= 0 ? "▲ +" : "▼ ";
    return `${arrow}${formatVnNumber(n, decimals)}%`;
}

export function formatSignedAbs(val, decimals = 1, suffix = "") {
    if (val === null || val === undefined || Number.isNaN(Number(val))) {
        return "—";
    }
    const n = Number(val);
    const sign = n >= 0 ? "+" : "";
    return `${sign}${formatVnNumber(n, decimals)}${suffix}`;
}

export function formatShortDate(isoDate) {
    if (!isoDate || typeof isoDate !== "string") {
        return "";
    }
    const parts = isoDate.split("-");
    if (parts.length !== 3) {
        return isoDate;
    }
    return `${parts[2]}/${parts[1]}`;
}

export function mapQuadrant(q) {
    const map = {
        star: { key: "star", label: "Dẫn đầu", pillCls: "qb-star", color: "#059669", dot: "#10B981" },
        brand_burn: { key: "brand_burn", label: "Cảnh báo CX", pillCls: "qb-burn", color: "#D97706", dot: "#F59E0B" },
        burn: { key: "brand_burn", label: "Cảnh báo CX", pillCls: "qb-burn", color: "#D97706", dot: "#F59E0B" },
        low_traffic: { key: "low_traffic", label: "Cần tăng trưởng", pillCls: "qb-quiet", color: "#2563EB", dot: "#2563EB" },
        quiet: { key: "low_traffic", label: "Cần tăng trưởng", pillCls: "qb-quiet", color: "#2563EB", dot: "#2563EB" },
        red_alert: { key: "red_alert", label: "Cần chấn chỉnh", pillCls: "qb-alert", color: "#DC2626", dot: "#EF4444" },
        alert: { key: "red_alert", label: "Cần chấn chỉnh", pillCls: "qb-alert", color: "#DC2626", dot: "#EF4444" },
    };
    return map[q] || map.red_alert;
}

export function mapPHuman(state) {
    const map = {
        achieved: { label: "Đạt mục tiêu", cls: "st-achieved", color: "#059669" },
        in_progress: { label: "Đang tích lũy", cls: "st-in_progress", color: "#2563EB" },
        warning: { label: "Cần cải thiện", cls: "st-warning", color: "#D97706" },
        failed: { label: "Chưa đạt", cls: "st-failed", color: "#DC2626" },
    };
    return map[state] || { label: "Đang theo dõi", cls: "st-in_progress", color: "#64748B" };
}

export function mapPeriodLabel(preset) {
    return {
        wtd: "Tuần này",
        mtd: "Tháng này",
        qtd: "Quý này",
        ytd: "Năm nay",
        custom: "Tùy chọn",
    }[preset] || "Tháng này";
}

export function mapPrevPeriodLabel(preset) {
    return {
        wtd: "so với tuần trước",
        mtd: "so với kỳ trước",
        qtd: "so với quý trước",
        ytd: "so với năm trước",
        custom: "so với kỳ liền trước",
    }[preset] || "so với kỳ trước";
}

export function mapAcqSource(code) {
    return {
        qr_static: "QR tĩnh tại bàn",
        qr_dynamic: "QR động hóa đơn",
        ticket_close: "Khảo sát sau đóng phiếu",
        ticket_walkin: "Phiếu sự cố vãng lai",
        pos_cashier: "Thu ngân POS đăng ký",
        pos_staff: "Thu ngân POS đăng ký",
        manual: "Thủ công / Khác",
    }[code] || code || "Khác";
}

export function mapSurveySource(code) {
    return {
        ticket_close: "Sau đóng phiếu sự cố",
        qr_static: "QR tĩnh tại bàn",
        qr_dynamic: "QR động hóa đơn POS",
        pos: "Tại quầy POS",
        call_center: "Tổng đài CSKH",
        email: "Email",
        delivery: "Giao hàng / App",
        booking: "Đặt bàn / Hotline",
        other: "Khác",
    }[code] || code || "Khác";
}

export function clamp(value, lo, hi) {
    return Math.max(lo, Math.min(hi, value));
}
