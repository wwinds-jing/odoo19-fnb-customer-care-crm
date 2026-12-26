/** @odoo-module **/
import { clamp } from "./formatters";

/**
 * 28-iteration force-directed label relaxation preventing overlap with
 * sibling labels and branch plot dots on the Gartner 4-quadrant SVG matrix.
 */
export function relaxLabels(items, bounds) {
    const { W = 640, H = 338, pL = 46, pR = 20, pT = 18, pB = 36 } = bounds || {};
    const pw = W - pL - pR;

    const boxes = (items || []).map((it) => {
        const label = String(it.name || "");
        const w = Math.max(76, Math.min(180, label.length * 6.4 + 22));
        const h = 21;
        const prefDx = it.sx > pL + pw * 0.72 ? -w - 14 : 14;
        const prefDy = it.sy < pT + 38 ? 14 : -h - 8;
        return {
            ...it,
            w,
            h,
            x: clamp(it.sx + prefDx, pL + 6, W - pR - w - 6),
            y: clamp(it.sy + prefDy, pT + 26, H - pB - h - 18),
        };
    });

    for (let iter = 0; iter < 28; iter++) {
        for (let i = 0; i < boxes.length; i++) {
            for (let j = i + 1; j < boxes.length; j++) {
                const A = boxes[i];
                const B = boxes[j];
                const ox = Math.min(A.x + A.w + 6, B.x + B.w + 6) - Math.max(A.x, B.x);
                const oy = Math.min(A.y + A.h + 5, B.y + B.h + 5) - Math.max(A.y, B.y);
                if (ox > 0 && oy > 0) {
                    if (oy <= ox) {
                        const shift = oy * 0.55;
                        if (A.y <= B.y) {
                            A.y -= shift;
                            B.y += shift;
                        } else {
                            A.y += shift;
                            B.y -= shift;
                        }
                    } else {
                        const shift = ox * 0.55;
                        if (A.x <= B.x) {
                            A.x -= shift;
                            B.x += shift;
                        } else {
                            A.x += shift;
                            B.x -= shift;
                        }
                    }
                }
            }
            const A = boxes[i];
            for (const d of boxes) {
                const pad = (d.r || 8) + 7;
                const nx = clamp(d.sx, A.x, A.x + A.w);
                const ny = clamp(d.sy, A.y, A.y + A.h);
                const dx = nx - d.sx;
                const dy = ny - d.sy;
                const dist = Math.hypot(dx, dy);
                if (dist < pad) {
                    const push = (pad - dist) * 0.65;
                    if (Math.abs(dy) >= Math.abs(dx)) {
                        A.y += A.y + A.h / 2 >= d.sy ? push : -push;
                    } else {
                        A.x += A.x + A.w / 2 >= d.sx ? push : -push;
                    }
                }
            }
            A.x = clamp(A.x, pL + 6, W - pR - A.w - 6);
            A.y = clamp(A.y, pT + 26, H - pB - A.h - 18);
        }
    }
    return boxes;
}
