/** @odoo-module **/

/**
 * Deterministic binary-split treemap layout matching bod_dashboard_final_locked.html.
 * Splits items recursively so area is strictly proportional to weight.
 */
export function splitTreemap(list, x, y, w, h, out) {
    if (!list || !list.length) {
        return;
    }
    if (list.length === 1) {
        out[list[0].id] = { x, y, w, h };
        return;
    }
    const total = list.reduce((sum, d) => sum + (d.weight || 0), 0) || 1;
    let acc = 0;
    let splitIdx = 1;
    let bestDiff = Infinity;
    for (let i = 0; i < list.length - 1; i++) {
        acc += list[i].weight || 0;
        const diff = Math.abs(acc / total - 0.5);
        if (diff < bestDiff) {
            bestDiff = diff;
            splitIdx = i + 1;
        }
    }
    const left = list.slice(0, splitIdx);
    const right = list.slice(splitIdx);
    const leftRatio = (left.reduce((sum, d) => sum + (d.weight || 0), 0) / total) || 0.5;
    if (w >= h) {
        const w1 = w * leftRatio;
        splitTreemap(left, x, y, w1, h, out);
        splitTreemap(right, x + w1, y, w - w1, h, out);
    } else {
        const h1 = h * leftRatio;
        splitTreemap(left, x, y, w, h1, out);
        splitTreemap(right, x, y + h1, w, h - h1, out);
    }
}

export function buildTreemapTiles(items, width, height, gap = 6) {
    if (!items || !items.length || width < 20 || height < 20) {
        return [];
    }
    const positive = items
        .map((it) => ({ ...it, weight: Math.max(Number(it.rawValue) || 0, 0.0001) }))
        .sort((a, b) => b.weight - a.weight);

    const rects = {};
    splitTreemap(positive, 0, 0, width, height, rects);

    return positive.map((it, idx) => {
        const r = rects[it.id] || { x: 0, y: 0, w: width, h: height };
        const tx = r.x + gap / 2;
        const ty = r.y + gap / 2;
        const tw = Math.max(0, r.w - gap);
        const th = Math.max(0, r.h - gap);
        const isTiny = tw < 130 || th < 80;
        const isCompact = !isTiny && (tw < 210 || th < 125);
        return {
            ...it,
            left: tx,
            top: ty,
            width: tw,
            height: th,
            cxPct: ((tx + tw / 2) / width) * 100,
            cyPct: ((ty + th / 2) / height) * 100,
            isHero: idx === 0,
            isTiny,
            isCompact,
            showSelfLabel: !isTiny && !isCompact && tw >= 210 && th >= 125,
        };
    });
}
