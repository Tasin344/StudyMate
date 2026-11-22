// Deterministic layout for the concept map (no chart library).
//
// 1. Layers: concepts are placed in columns by prerequisite depth (`level`:
//    foundations first), so "needs" arrows point one way.  A crowded level is
//    split into several adjacent columns, and two barycentre sweeps order each
//    column by the positions of its neighbours (fewer crossing arrows).
// 2. Forces: a short Fruchterman-Reingold pass (pairwise repulsion, edges as
//    springs, every concept pulled back towards its slot) relaxes the grid;
//    a seeded random generator keeps the result identical between renders.
// 3. Collisions: overlapping concepts (circle + label) are pushed apart.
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
 * @returns {{positions: Map<id, {x, y}>, width: number, height: number}}
 */
export function layoutGraph(nodes, edges, { vertical = false, compact = false, aspect = 0, fitWidth = 0, minScale = 0.75, iterations = 120, seed = 7 } = {}) {
    const positions = new Map();
    if (!nodes.length) return { positions, width: 400, height: 300 };
    const rand = mulberry32(seed ^ hashIds(nodes));
    // Spacing along the levels and across them; room for a circle plus its label.
    // Labels wrap onto two short lines (ConceptMap.wrapLabel), so columns can sit closer
    // together and rows need room for the second line.
    const alongGap = vertical ? 124 : compact ? 150 : 138;
    const acrossGap = vertical ? 150 : compact ? 70 : 98;
    const pad = compact ? 50 : 70;

    const ids = new Set(nodes.map(n => n.id));
    const links = edges.filter(e => ids.has(e.source) && ids.has(e.target) && e.source !== e.target);
    const prereqs = new Map(nodes.map(n => [n.id, []]));
    const deps = new Map(nodes.map(n => [n.id, []]));
    links.forEach(e => { prereqs.get(e.target).push(e.source); deps.get(e.source).push(e.target); });

    // Layers, then barycentre ordering (forward sweep by prerequisites, backward by dependents).
    const byLevel = new Map();
    [...nodes].sort((a, b) => (a.level || 0) - (b.level || 0) || (a.order || 0) - (b.order || 0)).forEach(n => {
        const level = n.level || 0;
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
                const key = (id) => { const m = mean((order === levels ? prereqs : deps).get(id).map(x => rank.get(x))); return m == null ? rank.get(id) : m; };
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
    const target = aspect > 0 ? (vertical ? 1 / aspect : aspect) : (vertical ? 0.6 : compact ? 2.2 : 1.7);
    // Width first: an arrangement that fits the frame's width at a readable size (``minScale``)
    // beats one that matches its shape but needs sideways scrolling (height can scroll, width
    // cannot be read). Among those that fit, the one closest to the frame's shape wins.
    let best = null;
    for (let perColumn = vertical ? 1 : 3; perColumn <= (vertical ? 4 : 12); perColumn++) {
        const option = place(perColumn);
        const w = (option.column - 1) * alongGap + 2 * pad, h = (option.rows - 1) * acrossGap + 2 * pad;
        const scale = Math.min(target / w, 1 / h);
        const screenWidth = vertical ? h : w;  // top-to-bottom: the rows of a level run across the screen
        const fits = !fitWidth || compact || fitWidth / screenWidth >= minScale;
        const better = !best
            || (fits && !best.fits)
            || (fits === best.fits && (fits ? scale > best.scale + 1e-9 : screenWidth < best.w));
        if (better) best = { ...option, scale, fits, w: screenWidth };
    }
    const { slot, column, rows } = best;
    const along = (column - 1) * alongGap + 2 * pad;
    const across = (rows - 1) * acrossGap + 2 * pad;
    const home = new Map();
    const pts = new Map();
    slot.forEach((s, id) => {
        const a = pad + s.col * alongGap;
        const c = across / 2 + (s.row - (s.count - 1) / 2) * acrossGap;
        home.set(id, { a, c });
        pts.set(id, { a: a + (rand() - 0.5) * 6, c: c + (rand() - 0.5) * 6 });
    });

    // A short force pass relaxes the grid towards the arrows.
    const list = [...pts.keys()];
    const k = acrossGap;
    let temperature = acrossGap / 2;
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
            const dc = p.c - q.c;
            const force = (dc * Math.abs(dc) / k) * (0.3 + 0.4 * (e.weight || 0.5));
            disp.get(e.source).c -= force; disp.get(e.target).c += force;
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
    const minA = alongGap * 0.8, minC = acrossGap * 0.85;
    const clampC = (v) => Math.min(across - pad, Math.max(pad, v));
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
    const rawW = vertical ? acrossSize : along, rawH = vertical ? along : acrossSize;
    const width = Math.max(rawW, compact ? 360 : vertical ? 280 : 420);
    const height = Math.max(rawH, compact ? 200 : 300);
    const dx = (width - rawW) / 2, dy = (height - rawH) / 2;
    positions.forEach(p => { p.x += dx; p.y += dy; });
    return { positions, width, height };
}
