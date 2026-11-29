// Deterministic layout for the concept map (no chart library).
//
// 1. Layers: linked concepts are placed in columns by prerequisite depth (`level`:
//    foundations first), so "needs" arrows point one way.  A foundation sits one
//    column before the first concept that needs it (short arrows instead of long
//    ones crossing the whole map).  A crowded level is split into several adjacent
//    columns, and two barycentre sweeps order each column by the positions of its
//    neighbours (fewer crossing arrows).
// 2. Spread: the slot grid is stretched to the frame's shape, so the map uses the
//    room it has instead of bunching its arrows in the middle.
// 3. Forces: a short Fruchterman-Reingold pass (pairwise repulsion, edges as
//    springs, every concept pulled back towards its slot, arrows pushing aside the
//    concepts they would cross) relaxes the grid; a seeded random generator keeps
//    the result identical between renders.
// 4. Collisions: overlapping concepts (circle + label) are pushed apart.
// 5. Concepts without any link are set in a tidy grid below the map (`loose` says
//    where, for its caption) instead of a long column beside the foundations.
//
// `vertical` lays the levels out top to bottom (narrow screens).  Returns the
// positions and the canvas size the SVG viewBox should use.

function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
        a = (a + 0x6d2b79f5) >>> 0;
        let t = a;
        t = Math.imul(t ^ (t >>> 15), t | 1);
        t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
}

function hashIds(nodes) {
    let h = 2166136261;
    for (const n of nodes) {
        const s = String(n.id);
        for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
    }
    return h >>> 0;
}

const mean = (xs) => (xs.length ? xs.reduce((s, x) => s + x, 0) / xs.length : null);

/**
 * @param {{id, level?, order?}[]} nodes
 * @param {{source, target, weight?}[]} edges  source = prerequisite, target = dependent
 * @returns {{positions: Map<id, {x, y}>, width: number, height: number, loose: {y, x0, x1} | null}}
 */
export function layoutGraph(nodes, edges, { vertical = false, compact = false, aspect = 0, fitWidth = 0, fitHeight = 0, maxScale = 1.1, minScale = 0.75, iterations = 120, seed = 7 } = {}) {
    const positions = new Map();
    if (!nodes.length) return { positions, width: 400, height: 300, loose: null };
    const rand = mulberry32(seed ^ hashIds(nodes));
    // Spacing along the levels and across them; room for a circle plus its label.
    // Labels wrap onto two short lines (ConceptMap.wrapLabel), so columns can sit closer
    // together and rows need room for the second line.
    // Labels wrap at ~15 characters (ConceptMap.wrapLabel), about 110 units wide.
    const alongGap = vertical ? 124 : compact ? 150 : 124;
    const acrossGap = vertical ? 150 : compact ? 70 : 100;
    const pad = compact ? 50 : vertical ? 70 : 58;

    const ids = new Set(nodes.map(n => n.id));
    const links = edges.filter(e => ids.has(e.source) && ids.has(e.target) && e.source !== e.target);
    const linked = new Set();
    links.forEach(e => { linked.add(e.source); linked.add(e.target); });
    // Concepts nothing links to get their own tidy grid (full map only; the quiz's mini map is small).
    const separate = !compact && linked.size >= 2 && linked.size < nodes.length;
    const graphNodes = separate ? nodes.filter(n => linked.has(n.id)) : nodes;
    const looseNodes = separate ? nodes.filter(n => !linked.has(n.id)).sort((a, b) => (a.order || 0) - (b.order || 0)) : [];
    const prereqs = new Map(nodes.map(n => [n.id, []]));
    const deps = new Map(nodes.map(n => [n.id, []]));
    links.forEach(e => { prereqs.get(e.target).push(e.source); deps.get(e.source).push(e.target); });

    // A foundation (nothing below it) sits right before the first concept that needs it.
    const levelOf = new Map(graphNodes.map(n => [n.id, n.level || 0]));
    graphNodes.forEach(n => {
        const below = deps.get(n.id);
        if (prereqs.get(n.id).length || !below.length) return;
        const first = Math.min(...below.map(id => levelOf.get(id)));
        if (first - 1 > levelOf.get(n.id)) levelOf.set(n.id, first - 1);
    });

    // Layers, then barycentre ordering (forward sweep by prerequisites, backward by dependents).
    const byLevel = new Map();
    [...graphNodes].sort((a, b) => levelOf.get(a.id) - levelOf.get(b.id) || (a.order || 0) - (b.order || 0)).forEach(n => {
        const level = levelOf.get(n.id);
        if (!byLevel.has(level)) byLevel.set(level, []);
        byLevel.get(level).push(n.id);
    });
    const levels = [...byLevel.keys()].sort((a, b) => a - b);
    const rank = new Map();
    const setRanks = () => levels.forEach(l => byLevel.get(l).forEach((id, i) => rank.set(id, i / Math.max(1, byLevel.get(l).length - 1))));
    setRanks();
    for (let sweep = 0; sweep < 2; sweep++) {
        for (const order of [levels, [...levels].reverse()]) {
            for (const l of order) {
                const list = byLevel.get(l);
                const key = (id) => { const m = mean((order === levels ? prereqs : deps).get(id).filter(x => rank.has(x)).map(x => rank.get(x))); return m == null ? rank.get(id) : m; };
                list.sort((a, b) => key(a) - key(b));
                setRanks();
            }
        }
    }

    // Slots: a crowded level spills into extra adjacent columns.  The column
    // height is chosen so the canvas best fits the container's aspect ratio.
    const place = (perColumn) => {
        const slot = new Map();
        let column = 0, rows = 1;
        for (const l of levels) {
            const list = byLevel.get(l);
            const cols = Math.ceil(list.length / perColumn);
            for (let c = 0; c < cols; c++) {
                const chunk = list.filter((_, i) => i % cols === c);
                rows = Math.max(rows, chunk.length);
                chunk.forEach((id, i) => slot.set(id, { col: column + c, row: i, count: chunk.length }));
            }
            column += cols;
        }
        return { slot, column, rows };
    };
    // The loose concepts' grid below the map: as many per row as fit the map's width.
    const looseGap = vertical ? acrossGap : alongGap;            // between neighbours in a row (screen x)
    const looseRowGap = vertical ? 0.85 * alongGap : acrossGap;  // between rows (screen y)
    const looseGrid = (screenWidth) => {
        if (!looseNodes.length) return { perRow: 0, rows: 0, extra: 0 };
        const perRow = Math.max(1, Math.min(looseNodes.length, Math.floor((screenWidth - 2 * pad) / looseGap) + 1));
        const rows = Math.ceil(looseNodes.length / perRow);
        return { perRow, rows, extra: 0.6 * looseRowGap + rows * looseRowGap };  // caption + rows
    };
    const target = aspect > 0 ? (vertical ? 1 / aspect : aspect) : (vertical ? 0.6 : compact ? 2.2 : 1.7);
    // Width first: an arrangement that fits the frame's width at a readable size (``minScale``)
    // beats one that matches its shape but needs sideways scrolling (height can scroll, width
    // cannot be read). Among those that fit, the one closest to the frame's shape wins.
    let best = null;
    for (let perColumn = vertical ? 1 : 3; perColumn <= (vertical ? 4 : 12); perColumn++) {
        const option = place(perColumn);
        let w = (option.column - 1) * alongGap + 2 * pad, h = (option.rows - 1) * acrossGap + 2 * pad;
        const screenWidth = vertical ? h : w;  // top-to-bottom: the rows of a level run across the screen
        const extra = looseGrid(Math.max(screenWidth, fitWidth || 0)).extra;
        if (vertical) w += extra; else h += extra;
        // With the frame's size known, the arrangement drawn largest wins; otherwise the one
        // closest to the frame's shape.
        const [sw, sh] = vertical ? [h, w] : [w, h];
        const scale = fitWidth > 0 && fitHeight > 0 ? Math.min(fitWidth / sw, fitHeight / sh, maxScale) : Math.min(target / w, 1 / h);
        const fits = !fitWidth || compact || fitWidth / screenWidth >= minScale;
        const better = !best
            || (fits && !best.fits)
            || (fits === best.fits && (fits ? scale > best.scale + 1e-9 : screenWidth < best.w));
        if (better) best = { ...option, scale, fits, w: screenWidth, along: w, across: h };
    }
    const { slot, column, rows } = best;
    // Spread: the drawing is scaled to fit the frame; when the height decides that scale, the
    // spare width is used to pull the columns apart (and the other way round), so the arrows
    // do not bunch up in the middle of an otherwise empty frame.
    let aGap = alongGap, cGap = acrossGap;
    if (!compact && fitWidth > 0 && fitHeight > 0 && column > 1 && rows > 1) {
        const screenW = vertical ? best.across : best.along, screenH = vertical ? best.along : best.across;
        const s = Math.min(fitWidth / screenW, fitHeight / screenH, maxScale);
        // The drawing is never shown below ``minScale`` (it scrolls down instead), so the width
        // it may grow to is the frame's width at that scale - never wider (no sideways scrolling).
        const spareW = fitWidth / Math.max(s, minScale) - screenW, spareH = fitHeight / s - screenH;
        // Screen x is "along" in the horizontal layout, "across" top to bottom.
        const [spareA, spareC] = vertical ? [spareH, spareW] : [spareW, spareH];
        if (spareA > 8) aGap = Math.min(alongGap * 1.45, aGap + spareA / (column - 1));
        if (spareC > 8) cGap = Math.min(acrossGap * 1.35, cGap + spareC / (rows - 1));
    }
    const along = (column - 1) * aGap + 2 * pad;
    const across = (rows - 1) * cGap + 2 * pad;
    const home = new Map();
    const pts = new Map();
    slot.forEach((s, id) => {
        const a = pad + s.col * aGap;
        const c = across / 2 + (s.row - (s.count - 1) / 2) * cGap;
        home.set(id, { a, c });
        pts.set(id, { a: a + (rand() - 0.5) * 6, c: c + (rand() - 0.5) * 6 });
    });

    // A short force pass relaxes the grid towards the arrows.
    const list = [...pts.keys()];
    const k = cGap;
    // How far an arrow keeps from a concept it does not touch (circle above, label below).
    const clearBefore = vertical ? 70 : 34, clearAfter = vertical ? 70 : 64;
    let temperature = cGap / 2;
    const cooling = temperature / (iterations + 1);
    for (let step = 0; step < iterations; step++) {
        const disp = new Map(list.map(id => [id, { a: 0, c: 0 }]));
        for (let i = 0; i < list.length; i++) {
            const p = pts.get(list[i]);
            for (let j = i + 1; j < list.length; j++) {
                const q = pts.get(list[j]);
                let da = p.a - q.a, dc = p.c - q.c;
                let d = Math.hypot(da, dc);
                if (d > 3 * k) continue;
                if (d < 0.01) { da = rand() - 0.5; dc = rand() - 0.5; d = 0.5; }
                const force = (k * k) / d;
                disp.get(list[i]).a += (da / d) * force; disp.get(list[i]).c += (dc / d) * force;
                disp.get(list[j]).a -= (da / d) * force; disp.get(list[j]).c -= (dc / d) * force;
            }
        }
        for (const e of links) {
            const p = pts.get(e.source), q = pts.get(e.target);
            if (!p || !q) continue;
            const dc = p.c - q.c;
            const force = (dc * Math.abs(dc) / k) * (0.3 + 0.4 * (e.weight || 0.5));
            disp.get(e.source).c -= force; disp.get(e.target).c += force;
            // An arrow passing through a concept it does not join pushes that concept aside.
            const lo = Math.min(p.a, q.a), hi = Math.max(p.a, q.a);
            if (hi - lo < 1) continue;
            for (const id of list) {
                if (id === e.source || id === e.target) continue;
                const n = pts.get(id);
                if (n.a <= lo + 8 || n.a >= hi - 8) continue;
                const at = p.c + ((q.c - p.c) * (n.a - p.a)) / (q.a - p.a);
                const gap = at - n.c;  // > 0: the arrow runs on the label's side
                if (gap > -clearBefore && gap < clearAfter) {
                    const away = gap > (clearAfter - clearBefore) / 2 ? -(clearAfter - gap) : clearBefore + gap;
                    disp.get(id).c += Math.sign(away || 1) * Math.min(k, Math.abs(away)) * 1.5;
                }
            }
        }
        for (const id of list) {
            const p = pts.get(id), h = home.get(id), dv = disp.get(id);
            dv.a += (h.a - p.a) * 4;   // keep the layer order
            dv.c += (h.c - p.c) * 0.6;
            const len = Math.max(0.01, Math.hypot(dv.a, dv.c));
            const move = Math.min(len, temperature);
            p.a = Math.min(along - pad, Math.max(pad, p.a + (dv.a / len) * move));
            p.c = Math.min(across - pad, Math.max(pad, p.c + (dv.c / len) * move));
        }
        temperature = Math.max(0.5, temperature - cooling);
    }

    // No two concepts (circle + label) overlap, and none leaves the planned band: pushing them
    // outwards made the canvas wider than the frame it was planned for (sideways scrolling on
    // phones). If they cannot be separated inside the band, the slot grid itself is used - its
    // slots never overlap (columns are alongGap apart, rows acrossGap apart).
    // Two-line labels: a concept below another one in the same column needs the full row gap.
    const minA = alongGap * (compact ? 0.8 : 0.92), minC = acrossGap * (compact || vertical ? 0.85 : 1);
    // Left to right the map may grow downwards (the frame scrolls down, never sideways).
    const clampC = (v) => (vertical || compact ? Math.min(across - pad, Math.max(pad, v)) : v);
    let clear = false;
    for (let pass = 0; pass < 60 && !clear; pass++) {
        clear = true;
        for (let i = 0; i < list.length; i++) {
            for (let j = i + 1; j < list.length; j++) {
                const p = pts.get(list[i]), q = pts.get(list[j]);
                if (Math.abs(p.a - q.a) >= minA || Math.abs(p.c - q.c) >= minC) continue;
                const push = (minC - Math.abs(p.c - q.c)) / 2 + 0.5;
                const dir = p.c < q.c || (p.c === q.c && i < j) ? -1 : 1;
                const p0 = p.c, q0 = q.c;
                p.c = clampC(p.c + dir * push); q.c = clampC(q.c - dir * push);
                // One of them is against the edge: the other one takes the whole push.
                if (Math.abs(p.c - p0) < push - 0.01) q.c = clampC(q.c - dir * (push - Math.abs(p.c - p0)));
                if (Math.abs(q.c - q0) < push - 0.01) p.c = clampC(p.c + dir * (push - Math.abs(q.c - q0)));
                clear = false;
            }
        }
    }
    if (!clear) pts.forEach((p, id) => { const h = home.get(id); p.a = h.a; p.c = h.c; });
    let lo = Infinity, hi = -Infinity;
    pts.forEach(p => { lo = Math.min(lo, p.c); hi = Math.max(hi, p.c); });
    const shift = pad - lo;
    const acrossSize = Math.max(across, hi - lo + 2 * pad);
    pts.forEach((p, id) => {
        const c = p.c + shift;
        positions.set(id, vertical ? { x: c, y: p.a } : { x: p.a, y: c });
    });
    let rawW = vertical ? acrossSize : along, rawH = vertical ? along : acrossSize;

    // The loose concepts: a centred grid under the map, with room for a caption above it.
    let loose = null;
    if (looseNodes.length) {
        const minWidth = compact ? 360 : vertical ? 280 : 420;
        const gridWidth = Math.max(rawW, minWidth);
        const grid = looseGrid(gridWidth);
        const captionY = rawH - pad + 0.6 * looseRowGap + 6;
        const firstRow = captionY + 0.25 * looseRowGap + 22 + 9;  // caption, then the circle's halo
        looseNodes.forEach((n, i) => {
            const row = Math.floor(i / grid.perRow);
            const inRow = Math.min(grid.perRow, looseNodes.length - row * grid.perRow);
            const x = gridWidth / 2 + (i % grid.perRow - (inRow - 1) / 2) * looseGap - (gridWidth - rawW) / 2;
            positions.set(n.id, { x, y: firstRow + row * looseRowGap });
        });
        loose = { y: captionY, x0: pad / 2, x1: rawW - pad / 2 };
        rawH = firstRow + (grid.rows - 1) * looseRowGap + pad;
    }
    const width = Math.max(rawW, compact ? 360 : vertical ? 280 : 420);
    const height = Math.max(rawH, compact ? 200 : 300);
    const dx = (width - rawW) / 2, dy = (height - rawH) / 2;
    positions.forEach(p => { p.x += dx; p.y += dy; });
    if (loose) loose = { y: loose.y + dy, x0: loose.x0 + dx, x1: loose.x1 + dx };
    return { positions, width, height, loose, curves: compact ? new Map() : routeAround(nodes, links, positions) };
}

/** Where a concept's circle and label sit around its centre (full map: r 22, labels up to two lines). */
function nodeBox(n, p) {
    const chars = Math.min(15, Math.max(...String(n.name || '').split(/\s+/).map(w => w.length), Math.ceil(String(n.name || '').length / 2)));
    const half = Math.max(31, chars * 3.7 + 4);
    return { x0: p.x - half, x1: p.x + half, y0: p.y - 31, y1: p.y + 66 };
}

const quad = (a, c, b, t) => ({ x: (1 - t) * (1 - t) * a.x + 2 * (1 - t) * t * c.x + t * t * b.x, y: (1 - t) * (1 - t) * a.y + 2 * (1 - t) * t * c.y + t * t * b.y });

/**
 * An arrow that would run through another concept bends around it: the smallest sideways bend
 * (a quadratic curve's control point) that clears every circle and label wins. Returns
 * Map<"source>target", {x, y}> for the arrows that bend; the others stay straight.
 */
function routeAround(nodes, links, positions) {
    const curves = new Map();
    const boxes = nodes.map(n => [n.id, nodeBox(n, positions.get(n.id))]);
    for (const e of links) {
        const a = positions.get(e.source), b = positions.get(e.target);
        const len = Math.hypot(b.x - a.x, b.y - a.y);
        if (len < 1) continue;
        const others = boxes.filter(([id, bx]) => id !== e.source && id !== e.target
            && bx.x1 > Math.min(a.x, b.x) - 140 && bx.x0 < Math.max(a.x, b.x) + 140 && bx.y1 > Math.min(a.y, b.y) - 140 && bx.y0 < Math.max(a.y, b.y) + 140);
        const hits = (c) => {
            let n = 0;
            for (let t = 0.05; t <= 0.95; t += 0.015) {
                const p = quad(a, c, b, t);
                for (const [, bx] of others) if (p.x > bx.x0 && p.x < bx.x1 && p.y > bx.y0 && p.y < bx.y1) { n++; break; }
            }
            return n;
        };
        const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
        if (!hits(mid)) continue;
        const nx = -(b.y - a.y) / len, ny = (b.x - a.x) / len;
        let best = { c: mid, n: hits(mid) };
        for (const off of [36, -36, 72, -72, 110, -110, 150, -150, 200, -200]) {
            const c = { x: mid.x + nx * off, y: mid.y + ny * off };
            const n = hits(c);
            if (n < best.n) best = { c, n };
            if (!n) break;
        }
        if (best.c !== mid) curves.set(`${e.source}>${e.target}`, best.c);
    }
    return curves;
}
