// LaTeX in model answers, shown as plain text with Unicode symbols - the same rules as
// apps/ai_engine/mathtext.py (checked against the same table by scripts/check-mathtext.mjs).
// "\frac{\vec{a} + \vec{b}}{2}" -> "(a⃗ + b⃗)/2", "3\hat{i}" -> "3î", "x^2" -> "x²".
// Text without LaTeX is returned unchanged, except "x^2" -> "x²"; code ("printf(\"\n\")",
// "arr_1"), file names and "$5 and $10" are left alone.

const zip = (a, b) => Object.fromEntries([...a].map((ch, i) => [ch, [...b][i]]));
const SUPERSCRIPT = zip('0123456789+-=()nixyabcdekmrt−', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱˣʸᵃᵇᶜᵈᵉᵏᵐʳᵗ⁻');
const SUBSCRIPT = zip('0123456789+-=()aeoxhklmnpstij', '₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜᵢⱼ');
const SYMBOLS = {
    times: '×', cdot: '·', div: '÷', pm: '±', mp: '∓', leq: '≤', le: '≤', geq: '≥', ge: '≥', neq: '≠', ne: '≠',
    approx: '≈', equiv: '≡', infty: '∞', pi: 'π', theta: 'θ', alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ',
    Delta: 'Δ', lambda: 'λ', mu: 'μ', sigma: 'σ', Sigma: 'Σ', omega: 'ω', Omega: 'Ω', phi: 'φ', epsilon: 'ε',
    rho: 'ρ', tau: 'τ', rightarrow: '→', to: '→', Rightarrow: '⇒', leftarrow: '←', Leftrightarrow: '⇔', in: '∈',
    notin: '∉', subset: '⊂', subseteq: '⊆', cup: '∪', cap: '∩', emptyset: '∅', therefore: '∴', because: '∵',
    angle: '∠', triangle: '△', circ: '°', degree: '°', sum: 'Σ', int: '∫', partial: '∂', nabla: '∇', forall: '∀',
    exists: '∃', perp: '⊥', parallel: '∥', cdots: '⋯', ldots: '…', dots: '…', log: 'log', ln: 'ln', sin: 'sin',
    cos: 'cos', tan: 'tan', cot: 'cot', sec: 'sec', csc: 'cosec', lim: 'lim', max: 'max', min: 'min', exp: 'exp',
};
const BLACKBOARD = { R: 'ℝ', N: 'ℕ', Z: 'ℤ', Q: 'ℚ', C: 'ℂ' };
const GROUP = '\\{([^{}]*)\\}';
const LATEX_RE = new RegExp(
    '\\\\(?:[dt]?frac|sqrt|vec|hat|widehat|bar|overline|times|cdot|div|pm|leq?|geq?|neq?|approx|infty|pi|theta'
    + '|alpha|beta|gamma|delta|lambda|sigma|omega|log|ln|sin|cos|tan|left|right|mathbb|mathrm|text|rightarrow'
    + '|Rightarrow|circ|angle|triangle|therefore|sum|int|lim)(?![A-Za-z])|[\\^_]\\{|\\$[^$\\n]*[\\\\^_{][^$\\n]*\\$', 'u');

const simple = (s) => /^[\p{L}\p{N}\p{M}_\u20d0-\u20ff²³¹⁰-⁹ⁿ·.]+$/u.test(s.trim());
const wrap = (s) => (simple(s) ? s.trim() : `(${s.trim()})`);
const script = (s, table, mark) => {
    const t = s.trim();
    return t && [...t].every(ch => ch in table) ? [...t].map(ch => table[ch]).join('') : `${mark}${wrap(t)}`;
};
const accent = (letters, mark) => {
    const t = letters.trim();
    if (mark === '\u0302' && (t === 'i' || t === 'j')) return t === 'i' ? 'î' : 'ĵ';
    return t + mark;
};
const alnum = (ch) => /[\p{L}\p{N}]/u.test(ch || '');

export function mathText(text) {
    if (!text) return text;
    if (!LATEX_RE.test(text)) return text.replace(/(?<=[\p{L}\p{N})])\^(\d+)(?![\p{L}\p{N}_])/gu, (_, d) => script(d, SUPERSCRIPT, '^'));
    let out = text;
    out = out.replace(/\$\$([\s\S]+?)\$\$|\$([^$\n]*[\\^_{][^$\n]*)\$/g, (_, a, b) => a || b);
    out = out.replace(/\\[()[\]]/g, '');
    out = out.replace(/\\(?:left|right|big|Big|bigg|Bigg)(?=[()[\]|.\\])\.?/g, '');
    out = out.replace(new RegExp('\\\\(?:text|mathrm|mathbf|mathit|operatorname|textbf|textit|mbox)' + GROUP, 'g'), '$1');
    out = out.replace(/\\mathbb\{([A-Z])\}/g, (_, l) => BLACKBOARD[l] || l);
    out = out.replace(/\\(?:quad|qquad|,|;|:|!|\s)/g, ' ');
    out = out.replace(/\\\{/g, '{').replace(/\\\}/g, '}').replace(/\\%/g, '%');
    for (let i = 0; i < 6; i += 1) {
        const before = out;
        out = out.replace(new RegExp('\\\\vec' + GROUP, 'g'), (_, a) => accent(a, '\u20d7'));
        out = out.replace(new RegExp('\\\\(?:hat|widehat)' + GROUP, 'g'), (_, a) => accent(a, '\u0302'));
        out = out.replace(new RegExp('\\\\(?:bar|overline)' + GROUP, 'g'), (_, a) => accent(a, '\u0305'));
        out = out.replace(new RegExp('\\\\[dt]?frac' + GROUP + GROUP, 'g'), (m, a, b, offset, whole) => {
            const frac = `${wrap(a)}/${wrap(b)}`;
            const after = whole[offset + m.length] || '';
            const before = offset ? whole[offset - 1] : '';
            return (after && (alnum(after) || after === '(' || after === '\\')) || alnum(before) ? `(${frac})` : frac;
        });
        out = out.replace(new RegExp('\\\\sqrt\\[([^\\]]+)\\]' + GROUP, 'g'), (_, n, a) => `${script(n, SUPERSCRIPT, '')}√${wrap(a)}`);
        out = out.replace(new RegExp('\\\\sqrt' + GROUP, 'g'), (_, a) => `√${wrap(a)}`);
        out = out.replace(/\\sqrt\s*([0-9A-Za-z])/g, '√$1');  // "\sqrt3", "\sqrt x"
        out = out.replace(/\^\{\\circ\}|\^\\circ/g, '°');
        out = out.replace(new RegExp('\\^' + GROUP, 'g'), (_, a) => script(a, SUPERSCRIPT, '^'));
        out = out.replace(new RegExp('_' + GROUP, 'g'), (_, a) => script(a, SUBSCRIPT, '_'));
        if (out === before) break;
    }
    out = out.replace(/\\([A-Za-z]+)/g, (m, name) => (name in SYMBOLS ? SYMBOLS[name] : m));
    // Subscripts first: "\log_n^m" -> "logₙᵐ".
    out = out.replace(/(?<=[A-Za-z)])_([0-9a-z])(?![\p{L}\p{N}_])/gu, (_, c) => script(c, SUBSCRIPT, '_'));
    out = out.replace(/(?<=[\p{L}\p{N}_)])\^([0-9a-z])/gu, (_, c) => script(c, SUPERSCRIPT, '^'));
    return out.replace(/[ \t]{2,}/g, ' ');
}

// While an answer streams it is shown as plain text: maths converted, code blocks left as written
// ("x^2" in code is an XOR, not a square).
export function mathTextOutsideCode(text) {
    let inFence = false;
    return String(text || '').split('\n').map(line => {
        if (/^\s*```/.test(line)) { inFence = !inFence; return line; }
        return inFence ? line : mathText(line);
    }).join('\n');
}
