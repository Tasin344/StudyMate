// The concept map drawn in SVG: nodes coloured AND labelled by mastery, arrows
// from a prerequisite to the concept that needs it, pan (drag), zoom (buttons,
// ctrl/pinch + wheel, two-finger pinch) and keyboard selection.
import React, { useEffect, useMemo, useRef, useState, useLayoutEffect } from 'react';
import { ICON_BTN, reducedMotion } from '../components/ui';
import { locale, t } from '../lib/i18n';
import { layoutGraph } from './layout';
import './learner.css';

export const MASTERED = 0.7;
export const pct = (p) => Math.round((Number(p) || 0) * 100);
/** "35%" with the active language's digits. */
export const pctText = (p) => `${new Intl.NumberFormat(locale()).format(pct(p))}%`;
/** A signed change in percentage points ("+12", "-7") with the active language's digits. */
export const deltaText = (d) => new Intl.NumberFormat(locale(), { signDisplay: 'exceptZero' }).format(d);
export function bandOf(p, fallback) {
    if (fallback === 'unknown' && p == null) return 'unknown';
    if (p == null) return fallback || 'unknown';
    return p >= MASTERED ? 'mastered' : p >= 0.4 ? 'learning' : 'weak';
}
export const bandLabel = (band) => t(`learner.band.${band}`);

const BAND_CLASS = { mastered: 'cm-node cm-mastered', learning: 'cm-node cm-learning', weak: 'cm-node cm-weak', unknown: 'cm-node cm-unknown' };
const BADGE_CLASS = {
    mastered: 'bg-emerald/10 text-emerald',
    learning: 'bg-accent/10 text-accent',
    weak: 'bg-rose/10 text-rose-soft',
    unknown: 'bg-white/10 text-ink-muted',
};

export function BandBadge({ band, className = '' }) {
    return <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-semibold ${BADGE_CLASS[band] || BADGE_CLASS.unknown} ${className}`}>{bandLabel(band)}</span>;
}

const short = (name, max) => (name.length > max ? name.slice(0, max - 1) + '…' : name);

/** A concept name on at most ``lines`` lines of about ``max`` characters (words kept whole). */
export function wrapLabel(name, max = 16, lines = 2) {
    const words = String(name || '').split(/\s+/).filter(Boolean);
    const out = [];
    let line = '';
    for (const word of words) {
        if (!line) { line = word; continue; }
        if ((line + ' ' + word).length <= max) { line += ' ' + word; continue; }
        out.push(line); line = word;
        if (out.length === lines) break;
    }
    if (out.length < lines && line) { out.push(line); line = ''; }
    const used = out.join(' ').length;
    const cut = used < String(name || '').trim().length;
    return out.map((l, i) => (i === out.length - 1 && cut ? short(l + '…', max) : short(l, max)));
}

/**
 * nodes: [{id, name, mastery, band, level, order}], edges: [{source, target, weight}]
 * values: optional {id: probability} overriding node.mastery (live updates)
 */
export function ConceptGraph({ nodes, edges, selectedId = null, onSelect, values = null, pulse = null, compact = false, label, className = '' }) {
    const wrapRef = useRef(null);
    const svgRef = useRef(null);
    const [boxWidth, setBoxWidth] = useState(0);
    // Levels run left to right while they fit side by side at a readable size; otherwise top to bottom.
    const levelCount = new Set(nodes.map(n => n.level || 0)).size;
    const minWidth = (levelCount - 1) * 138 + 140;
    const vertical = !compact && boxWidth > 0 && (boxWidth < 560 || boxWidth / minWidth < 0.75);
    // Fit the layout to the width and a comfortable height (the full map scrolls when it is larger).
    const viewHeight = compact ? 240 : Math.min(680, Math.max(320, (typeof window !== 'undefined' ? window.innerHeight : 800) * 0.62));
    const aspect = boxWidth ? Math.round((boxWidth / viewHeight) * 10) / 10 : 0;
    const [view, setView] = useState({ k: 1, x: 0, y: 0 });
    const [panning, setPanning] = useState(false);
    const pointers = useRef(new Map());
    const gesture = useRef(null);

    // Measure the frame before the first paint: the first render otherwise lays the map out
    // for an unknown width and shows it too wide for a moment.
    useLayoutEffect(() => {
        const el = wrapRef.current;
        if (el && el.clientWidth) setBoxWidth(Math.floor(el.clientWidth / 8) * 8);
    }, []);
    useEffect(() => {
        const el = wrapRef.current;
        if (!el || typeof ResizeObserver === 'undefined') return undefined;
        const ro = new ResizeObserver(([entry]) => {
            const width = Math.floor(entry.contentRect.width / 8) * 8;  // never wider than the frame
            setBoxWidth(prev => (prev === width ? prev : width));
        });
        ro.observe(el);
        return () => ro.disconnect();
    }, [compact]);

    const key = nodes.map(n => n.id).join(',') + '|' + edges.map(e => `${e.source}>${e.target}`).join(',');
    // Left to right, the layout is planned for the frame's width AND a comfortable height, so the
    // map spreads into the room it has (top to bottom it grows downwards and scrolls).
    const planHeight = compact || vertical ? 0 : Math.round(viewHeight);
    // The full map keeps a gutter free on the right for the zoom buttons (they never cover a concept).
    const CONTROLS = compact || vertical ? 0 : 56;
    const fitBox = Math.max(0, boxWidth - CONTROLS);
    const layout = useMemo(() => layoutGraph(nodes, edges, { vertical, compact, aspect, fitWidth: fitBox, fitHeight: planHeight }), [key, vertical, compact, aspect, fitBox, planHeight]); // eslint-disable-line react-hooks/exhaustive-deps
    const positions = layout.positions;
    const curves = layout.curves || new Map();
    const size = { width: layout.width, height: layout.height };
    // The full map never shrinks its text below ~75%: a larger map scrolls inside its frame instead.
    // Fit the frame (width, and height while the text stays readable); never below ~75%.
    const frameHeight = typeof window !== 'undefined' ? window.innerHeight * 0.8 : 720;
    const heightFit = compact ? viewHeight / size.height : vertical ? 1.1 : Math.max(0.75, Math.min(1.1, frameHeight / size.height));
    // Top to bottom the frame scrolls down: leave room for its scrollbar.
    const fit = boxWidth ? Math.min((vertical ? boxWidth - 12 : fitBox) / size.width, heightFit) : 1;
    const scale = compact ? fit : Math.max(0.75, fit);
    const svgStyle = compact ? undefined : { width: `${Math.round(size.width * scale)}px`, height: `${Math.round(size.height * scale)}px` };
    useEffect(() => { setView({ k: 1, x: 0, y: 0 }); }, [key, vertical]);

    // Ctrl/⌘ + wheel (and trackpad pinch) zooms; a plain wheel keeps scrolling the page.
    useEffect(() => {
        const svg = svgRef.current;
        if (!svg) return undefined;
        const onWheel = (e) => {
            if (!(e.ctrlKey || e.metaKey)) return;
            e.preventDefault();
            zoomAt(e.deltaY < 0 ? 1.15 : 1 / 1.15, toSvg(e.clientX, e.clientY));
        };
        svg.addEventListener('wheel', onWheel, { passive: false });
        return () => svg.removeEventListener('wheel', onWheel);
    });

    const toSvg = (clientX, clientY) => {
        const svg = svgRef.current;
        const rect = svg.getBoundingClientRect();
        const scale = Math.min(rect.width / size.width, rect.height / size.height) || 1;
        const offX = (rect.width - size.width * scale) / 2, offY = (rect.height - size.height * scale) / 2;
        return { x: (clientX - rect.left - offX) / scale, y: (clientY - rect.top - offY) / scale, scale };
    };
    const zoomAt = (factor, at) => setView(v => {
        const k = Math.min(4, Math.max(0.4, v.k * factor));
        const p = at || { x: size.width / 2, y: size.height / 2 };
        return { k, x: p.x - ((p.x - v.x) * k) / v.k, y: p.y - ((p.y - v.y) * k) / v.k };
    });

    const onPointerDown = (e) => {
        if (e.target.closest && e.target.closest('.cm-node')) return;
        svgRef.current.setPointerCapture(e.pointerId);
        pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
        gesture.current = { view, start: new Map(pointers.current) };
        setPanning(true);
    };
    const onPointerMove = (e) => {
        if (!pointers.current.has(e.pointerId) || !gesture.current) return;
        pointers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
        const { view: v0, start } = gesture.current;
        const scale = toSvg(e.clientX, e.clientY).scale;
        const ids = [...pointers.current.keys()];
        if (ids.length >= 2 && start.size >= 2) {
            const [a, b] = ids.map(id => pointers.current.get(id));
            const [a0, b0] = ids.map(id => start.get(id) || pointers.current.get(id));
            const factor = Math.hypot(a.x - b.x, a.y - b.y) / Math.max(1, Math.hypot(a0.x - b0.x, a0.y - b0.y));
            const mid = toSvg((a0.x + b0.x) / 2, (a0.y + b0.y) / 2);
            const k = Math.min(4, Math.max(0.4, v0.k * factor));
            setView({ k, x: mid.x - ((mid.x - v0.x) * k) / v0.k, y: mid.y - ((mid.y - v0.y) * k) / v0.k });
        } else {
            const s0 = start.get(e.pointerId);
            if (!s0) return;
            setView({ ...v0, x: v0.x + (e.clientX - s0.x) / scale, y: v0.y + (e.clientY - s0.y) / scale });
        }
    };
    const onPointerUp = (e) => {
        pointers.current.delete(e.pointerId);
        gesture.current = pointers.current.size ? { view, start: new Map(pointers.current) } : null;
        if (!pointers.current.size) setPanning(false);
    };

    const r = compact ? 17 : 22;
    const related = new Set();
    if (selectedId != null) {
        related.add(selectedId);
        edges.forEach(e => { if (e.source === selectedId) related.add(e.target); if (e.target === selectedId) related.add(e.source); });
    }
    const valueOf = (n) => (values && values[n.id] != null ? values[n.id] : n.mastery);
    const bandFor = (n) => (values && values[n.id] != null ? bandOf(values[n.id]) : n.band || bandOf(n.mastery));
    const C = 2 * Math.PI * (r + 4);
    const nameMax = compact ? 16 : 17;
    const loose = !compact && layout.loose;

    return (
        <div ref={wrapRef} className={`relative ${className}`}>
            <div className={compact ? 'w-full h-full' : 'overflow-auto max-h-[80vh] rounded-2xl'}>
            {/* The full map is drawn only once its frame's width is known: never too wide, not even for a frame. */}
            {(compact || boxWidth > 0) && <svg ref={svgRef} viewBox={`0 0 ${size.width} ${size.height}`} preserveAspectRatio="xMidYMid meet" style={svgStyle}
                 className={`cm-svg text-ink ${compact ? 'cm-compact w-full h-full' : vertical ? 'block mx-auto' : 'block'} ${panning ? 'cm-panning' : ''}`} role="group" aria-label={label}
                 onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} onPointerCancel={onPointerUp}>
                <defs>
                    <marker id="cm-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                        <path d="M0,0 L10,5 L0,10 z" className="cm-arrow" />
                    </marker>
                    <marker id="cm-arrow-hi" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                        <path d="M0,0 L10,5 L0,10 z" className="cm-arrow-hi" />
                    </marker>
                </defs>
                <g transform={`translate(${view.x} ${view.y}) scale(${view.k})`}>
                    {loose && (
                        <g aria-hidden="true" className="cm-loose">
                            <line x1={loose.x0} x2={loose.x1} y1={loose.y - 14} y2={loose.y - 14} className="cm-loose-rule" />
                            <text x={(loose.x0 + loose.x1) / 2} y={loose.y + 4} textAnchor="middle" className="cm-loose-caption" fontSize="12.5">{t('learner.map.looseCaption')}</text>
                        </g>
                    )}
                    <g aria-hidden="true">
                        {edges.map(e => {
                            const a = positions.get(e.source), b = positions.get(e.target);
                            if (!a || !b) return null;
                            const gap = r + 6;
                            const hi = selectedId != null && (e.source === selectedId || e.target === selectedId);
                            const dim = selectedId != null && !hi;
                            const cls = `cm-edge ${hi ? 'cm-edge-hi' : ''} ${dim ? 'cm-edge-dim' : ''}`;
                            const common = { className: cls, strokeWidth: 1 + 2 * (e.weight || 0.5), markerEnd: `url(#${hi ? 'cm-arrow-hi' : 'cm-arrow'})` };
                            const bend = curves.get(`${e.source}>${e.target}`);
                            if (bend) {
                                // A bent arrow (it would cross another concept): start and end along its own tangents.
                                const unit = (from, to) => { const d = Math.max(1, Math.hypot(to.x - from.x, to.y - from.y)); return { x: (to.x - from.x) / d, y: (to.y - from.y) / d }; };
                                const s = unit(a, bend), f = unit(bend, b);
                                const d = `M${(a.x + s.x * gap).toFixed(1)},${(a.y + s.y * gap).toFixed(1)} Q${bend.x.toFixed(1)},${bend.y.toFixed(1)} ${(b.x - f.x * gap).toFixed(1)},${(b.y - f.y * gap).toFixed(1)}`;
                                return <path key={`${e.source}-${e.target}`} d={d} {...common} />;
                            }
                            const d = Math.max(1, Math.hypot(b.x - a.x, b.y - a.y));
                            const ux = (b.x - a.x) / d, uy = (b.y - a.y) / d;
                            return <line key={`${e.source}-${e.target}`} x1={a.x + ux * gap} y1={a.y + uy * gap} x2={b.x - ux * gap} y2={b.y - uy * gap} {...common} />;
                        })}
                    </g>
                    {nodes.map(n => {
                        const p = positions.get(n.id);
                        if (!p) return null;
                        const band = bandFor(n);
                        // No answers yet: a dashed, neutral circle with "?" - never the prior's percentage.
                        const untested = band === 'unknown';
                        const value = untested ? 0 : valueOf(n);
                        const selected = n.id === selectedId;
                        const dim = selectedId != null && !related.has(n.id);
                        const nameLines = compact ? [short(n.name, nameMax)] : wrapLabel(n.name, nameMax, 2);
                        // The accessible name starts with the visible text inside the control (the percentage);
                        // the name label below the circle is drawn outside it (WCAG 2.5.3 label in name).
                        const ariaLabel = untested
                            ? t('learner.map.nodeLabelUntested', { name: n.name })
                            : t('learner.map.nodeLabel', { name: n.name, mastery: pctText(value), band: bandLabel(band) });
                        const select = onSelect ? () => onSelect(n.id) : undefined;
                        return (
                            <g key={n.id} transform={`translate(${p.x} ${p.y})`} opacity={dim ? 0.45 : 1} data-untested={untested ? 'true' : undefined}
                               className={`${BAND_CLASS[band] || BAND_CLASS.unknown} ${selected ? 'cm-selected' : ''}`}>
                                <g role={onSelect ? 'button' : 'img'} tabIndex={onSelect ? 0 : undefined} aria-label={ariaLabel}
                                   aria-pressed={onSelect ? selected : undefined} onClick={select}
                                   onKeyDown={onSelect ? (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelect(n.id); } } : undefined}>
                                    <title>{ariaLabel}</title>
                                    <g key={pulse && pulse[n.id] ? `p${pulse[n.id]}` : 'still'} className={pulse && pulse[n.id] && !reducedMotion() ? 'cm-pulse' : ''}>
                                        <circle r={r + 9} className="cm-halo" />
                                        <circle r={r + 4} className="cm-track" strokeWidth="3" />
                                        {!untested && <circle r={r + 4} className="cm-ring" strokeWidth="3" transform="rotate(-90)"
                                                style={{ strokeDasharray: `${(Math.max(0, Math.min(1, value)) * C).toFixed(1)} ${C.toFixed(1)}` }} />}
                                        <circle r={r} className="cm-disc" />
                                        {untested
                                            ? <text className="cm-pct cm-untested" textAnchor="middle" dy="0.35em" fontSize={compact ? 13 : 15} aria-hidden="true">?</text>
                                            : <text className="cm-pct" textAnchor="middle" dy="0.35em" fontSize={compact ? 11 : 12.5}>{pctText(value)}</text>}
                                    </g>
                                </g>
                                <text className="cm-name" textAnchor="middle" y={r + 22} fontSize={compact ? 12 : 14} aria-hidden="true" onClick={select}>
                                    {nameLines.map((line, i) => <tspan key={i} x="0" dy={i === 0 ? 0 : '1.2em'}>{line}</tspan>)}
                                </text>
                            </g>
                        );
                    })}
                </g>
            </svg>}
            </div>
            {!compact && (
                <div className="absolute top-2 right-2 flex flex-col gap-1">
                    <button type="button" onClick={() => zoomAt(1.25)} className={ICON_BTN + ' glass'} aria-label={t('learner.map.zoomIn')}><i className="bi bi-plus-lg" /></button>
                    <button type="button" onClick={() => zoomAt(0.8)} className={ICON_BTN + ' glass'} aria-label={t('learner.map.zoomOut')}><i className="bi bi-dash-lg" /></button>
                    <button type="button" onClick={() => setView({ k: 1, x: 0, y: 0 })} className={ICON_BTN + ' glass'} aria-label={t('learner.map.resetView')}><i className="bi bi-arrows-fullscreen" /></button>
                </div>
            )}
        </div>
    );
}

export function Legend() {
    return (
        <ul className="flex flex-wrap gap-x-4 gap-y-2 text-xs text-ink-muted" aria-label={t('learner.map.legend')}>
            {['weak', 'learning', 'mastered', 'unknown'].map(b => (
                <li key={b} className="inline-flex items-center gap-1.5"><BandBadge band={b} /><span>{t(`learner.bandHint.${b}`)}</span></li>
            ))}
            <li className="inline-flex items-center gap-1.5"><i className="bi bi-arrow-right text-accent" aria-hidden="true" />{t('learner.map.arrowMeans')}</li>
        </ul>
    );
}

/** Mastery history as a small SVG line (before of the first event, then every after). */
export function Sparkline({ history, width = 240, height = 48 }) {
    const points = history.length ? [history[0].before, ...history.map(h => h.after)] : [];
    if (points.length < 2) return null;
    const step = width / (points.length - 1);
    const xy = points.map((p, i) => [i * step, height - 4 - p * (height - 8)]);
    const line = xy.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
    const last = xy[xy.length - 1];
    return (
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-12" role="img"
             aria-label={t('learner.panel.historyLabel', { count: history.length, from: pct(points[0]), to: pct(points[points.length - 1]) })}>
            <path d={`${line} L${width},${height} L0,${height} z`} className="cm-spark-area" />
            <path d={line} className="cm-spark" />
            <circle cx={last[0]} cy={last[1]} r="3.5" className="cm-spark-dot" />
        </svg>
    );
}
