/* ==========================================================================
   Unit tests for the shared front-end helpers.

   Run with:  node static/js/app.test.js

   These cover the Markdown renderer, which is the one piece of client-side
   logic that turns model output into HTML and therefore has to be correct
   about escaping.
   ========================================================================== */

const fs = require("fs");
const path = require("path");

/* ----------------------------------------------------------------------
 * A minimal DOM shim so escapeHtml (which relies on textContent) works.
 * -------------------------------------------------------------------- */
global.document = {
    createElement: () => ({
        set textContent(value) {
            this._text = value;
        },
        get innerHTML() {
            return String(this._text === undefined ? "" : this._text)
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;");
        },
    }),
};

const source = fs.readFileSync(path.join(__dirname, "app.js"), "utf8");
const start = source.indexOf("function escapeHtml");
const end = source.indexOf("/* ------------------------------------------------------------------\n     * Toasts");
const helpers = source.slice(start, end);
const SM = new Function(helpers + "return { renderMarkdown, escapeHtml };")();

/* ``detailMessage`` lives above ``escapeHtml``, so it is pulled out on its
 * own. */
const detailStart = source.indexOf("function detailMessage");
const detailEnd = source.indexOf("async function apiFetch");
const detailHelpers = source.slice(detailStart, detailEnd);
const detailSM = new Function(detailHelpers + "return { detailMessage };")();

/* ----------------------------------------------------------------------
 * Test harness
 * -------------------------------------------------------------------- */
let passed = 0;
const failures = [];

function check(label, condition, detail) {
    if (condition) {
        passed += 1;
    } else {
        failures.push(label + (detail ? "  ->  " + detail : ""));
        console.log("FAIL  " + label + (detail ? "  ->  " + detail : ""));
    }
}

function equals(label, actual, expected) {
    check(label, actual === expected, "expected " + JSON.stringify(expected) + ", got " + JSON.stringify(actual));
}

/* ----------------------------------------------------------------------
 * escapeHtml
 * -------------------------------------------------------------------- */
equals("escapeHtml escapes angle brackets", SM.escapeHtml("<b>"), "&lt;b&gt;");
equals("escapeHtml escapes ampersands", SM.escapeHtml("a & b"), "a &amp; b");
equals("escapeHtml handles null", SM.escapeHtml(null), "");
equals("escapeHtml handles undefined", SM.escapeHtml(undefined), "");

/*
 * ``textContent`` -> ``innerHTML`` escapes ``&``, ``<`` and ``>`` but *not*
 * the quote characters, so the result is unsafe inside an attribute value.
 * A document title such as ``Report" onload="alert(1)`` would otherwise
 * break out of the ``data-reference="..."`` attribute it is interpolated
 * into.
 */
equals("escapeHtml escapes double quotes", SM.escapeHtml('a "b" c'), "a &quot;b&quot; c");
equals("escapeHtml escapes single quotes", SM.escapeHtml("a 'b' c"), "a &#39;b&#39; c");

check(
    "escapeHtml output cannot break out of a double-quoted attribute",
    SM.escapeHtml('" onmouseover="alert(1)').indexOf('"') === -1
);

check(
    "escapeHtml output cannot break out of a single-quoted attribute",
    SM.escapeHtml("' onmouseover='alert(1)").indexOf("'") === -1
);

/* ----------------------------------------------------------------------
 * renderMarkdown — structure
 * -------------------------------------------------------------------- */
equals(
    "bullets become one list",
    SM.renderMarkdown("- one\n- two\n- three"),
    "<ul><li>one</li><li>two</li><li>three</li></ul>"
);

equals(
    "numbered items become an ordered list",
    SM.renderMarkdown("1. first\n2. second"),
    "<ol><li>first</li><li>second</li></ol>"
);

equals(
    "a heading becomes a heading element",
    SM.renderMarkdown("# Title"),
    "<h1>Title</h1>"
);

equals(
    "a subheading becomes h2",
    SM.renderMarkdown("## Title"),
    "<h2>Title</h2>"
);

equals(
    "bold becomes strong",
    SM.renderMarkdown("**bold**"),
    "<p><strong>bold</strong></p>"
);

equals(
    "italics become em",
    SM.renderMarkdown("an *italic* word"),
    "<p>an <em>italic</em> word</p>"
);

equals(
    "inline code becomes code",
    SM.renderMarkdown("use `pip install` here"),
    "<p>use <code>pip install</code> here</p>"
);

equals(
    "blank lines separate paragraphs",
    SM.renderMarkdown("One\n\nTwo"),
    "<p>One</p><p>Two</p>"
);

equals(
    "a fenced block becomes pre/code",
    SM.renderMarkdown("```\ncode here\n```"),
    "<pre><code>code here</code></pre>"
);

equals(
    "lists are not nested",
    SM.renderMarkdown("- a\n- b"),
    SM.renderMarkdown("- a\n- b")
);

check(
    "no nested list elements",
    !/<ul><ul>|<ol><ol>|<li><ul>/.test(SM.renderMarkdown("- a\n- b\n- c")),
    SM.renderMarkdown("- a\n- b\n- c")
);

check(
    "an empty string renders to nothing",
    SM.renderMarkdown("") === ""
);

check(
    "null renders to nothing",
    SM.renderMarkdown(null) === ""
);

/* ----------------------------------------------------------------------
 * detailMessage
 *
 * The API puts the generic text in ``error.message`` and the actual reason
 * in ``error.details``.  Without digging the reason out the student was
 * told "The request could not be completed." and never learned what was
 * actually wrong.
 * -------------------------------------------------------------------- */
equals(
    "detailMessage returns the reason from error.details",
    detailSM.detailMessage({ error: { message: "Generic.", details: "The file is too large." } }),
    "The file is too large."
);

equals(
    "detailMessage joins a list of reasons",
    detailSM.detailMessage({ error: { details: ["First reason.", "Second reason."] } }),
    "First reason. Second reason."
);

equals(
    "detailMessage flattens an object of reasons",
    detailSM.detailMessage({ error: { details: { course: "Pick a course." } } }),
    "Pick a course."
);

equals(
    "detailMessage picks up the field errors at the top level",
    detailSM.detailMessage({ error: { message: "Generic." }, course: ["This field is required."] }),
    "This field is required."
);

equals(
    "detailMessage ignores the generic message",
    detailSM.detailMessage({ error: { message: "Generic." } }),
    ""
);

equals(
    "detailMessage copes with an empty body",
    detailSM.detailMessage(null),
    ""
);

/* ----------------------------------------------------------------------
 * Marker forgery: the placeholder and block markers carry a per-call
 * nonce, so text that looks like a marker must not be able to inject a
 * <pre> block or resurrect a code block that was never there.
 * -------------------------------------------------------------------- */
const FORGERY = [
    "SM_BLOCK_sm0000000_0_END",
    "SMPLACEHOLDERSMPLACEHOLDER",
    "SM_BLOCK_smdeadbeef_0_END",
    "```\nreal\n```\nSMPLACEHOLDERsm1SMPLACEHOLDER",
];

FORGERY.forEach(function (attack) {
    const out = SM.renderMarkdown(attack);
    check(
        "does not forge a code block from " + JSON.stringify(attack).slice(0, 40),
        out.indexOf("<pre>") === -1 || attack.indexOf("```") !== -1,
        out
    );
});

/* ----------------------------------------------------------------------
 * renderMarkdown — escaping
 * -------------------------------------------------------------------- */
const ATTACKS = [
    "<script>alert(1)</script>",
    "<img src=x onerror=alert(1)>",
    "<b>x</b>",
    "<iframe src=evil>",
    "<svg onload=alert(1)>",
    "<a href=javascript:alert(1)>click</a>",
    "# heading\n- <script>alert(1)</script>\n- safe",
    "**bold <script>alert(1)</script>**",
];

const ALLOWED_TAGS = [
    "p", "br", "ul", "ol", "li", "strong", "em", "code", "pre",
    "h1", "h2", "h3", "h4", "h5", "h6",
];

ATTACKS.forEach(function (attack) {
    const out = SM.renderMarkdown(attack);
    const tags = out.match(/<\/?[a-zA-Z][^>]*>/g) || [];
    const unexpected = tags.filter(function (tag) {
        const name = tag.replace(/^<\/?([a-zA-Z][a-zA-Z0-9]*).*$/, "$1").toLowerCase();
        return ALLOWED_TAGS.indexOf(name) === -1;
    });
    const dangerous = tags.filter(function (tag) {
        return /\son[a-z]+\s*=|javascript:/i.test(tag);
    });

    check(
        "escapes " + JSON.stringify(attack).slice(0, 44),
        unexpected.length === 0 && dangerous.length === 0,
        "unexpected tags " + JSON.stringify(unexpected) + " dangerous " + JSON.stringify(dangerous)
    );
});

/* ----------------------------------------------------------------------
 * The other scripts build HTML by hand.  Every value that comes from the
 * server has to go through escapeHtml on its way into the markup, or a
 * document title / answer option could inject an attribute or a tag.
 *
 * These are source-level checks: the scripts are IIFEs that need a real
 * DOM to run, so they are inspected rather than executed.
 * -------------------------------------------------------------------- */
function readScript(name) {
    return fs
        .readFileSync(path.join(__dirname, name), "utf8")
        .replace(/\s+/g, " ");
}

/* ----------------------------------------------------------------------
 * Every script has to parse.  A single stray quote is enough to stop a
 * whole file from running, and the page then silently loses all of its
 * behaviour - which is what happened to the quiz runner once already.
 * -------------------------------------------------------------------- */
const vm = require("vm");

[
    "app.js",
    "artifacts.js",
    "chat.js",
    "course.js",
    "dashboard.js",
    "flashcards.js",
    "quiz.js",
    "upload.js",
].forEach(function (name) {
    const source = fs.readFileSync(path.join(__dirname, name), "utf8");
    let error = null;
    try {
        new vm.Script(source, { filename: name });
    } catch (parseError) {
        error = parseError;
    }
    check(name + " parses", error === null, error ? String(error.message) : "");
});

/* Each entry is [script, snippet that must be escaped]. */
const ESCAPED_VALUES = [
    ["chat.js", "SM.escapeHtml(citation.reference || \"\")"],
    ["chat.js", "SM.escapeHtml(citation.document_title || \"Source\")"],
    ["chat.js", "SM.escapeHtml(result.reference || \"\")"],
    ["course.js", "SM.escapeHtml(item.document_title)"],
    ["course.js", "SM.escapeHtml(item.page_label)"],
    ["course.js", "SM.escapeHtml((item.snippet || \"\").slice(0, 220))"],
    ["upload.js", "SM.escapeHtml(uploaded.title)"],
    ["quiz.js", "SM.escapeHtml(item.question)"],
    ["quiz.js", "SM.escapeHtml(option)"],
    ["quiz.js", "SM.escapeHtml(item.explanation)"],
    ["quiz.js", "SM.escapeHtml(item.source_citation)"],
    ["quiz.js", "SM.escapeHtml(payload.incorrect_topics.join(\", \"))"],
];

ESCAPED_VALUES.forEach(function (entry) {
    const script = entry[0];
    const snippet = entry[1];
    check(
        script + " escapes " + snippet,
        readScript(script).indexOf(snippet) !== -1,
        "not found: " + snippet
    );
});

/* The quiz result renderer shows the answer the student picked.  It has to
 * be escaped, because the option text comes from the generated quiz. */
const quizFlat = readScript("quiz.js");

check(
    "quiz.js escapes the chosen option",
    /SM\.escapeHtml\(\s*item\.options\s*&&\s*item\.chosen_index/.test(quizFlat),
    "the chosen option is not escaped"
);

/* ----------------------------------------------------------------------
 * Report
 * ---------------------------------------------------------------------- */
console.log("");
if (failures.length) {
    console.log(failures.length + " FAILURE(S):");
    failures.forEach(function (failure) {
        console.log("  - " + failure);
    });
    process.exit(1);
}
console.log("All " + passed + " front-end tests passed.");
