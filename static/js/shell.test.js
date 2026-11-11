/* ==========================================================================
   Unit tests for the application shell.

   Run with:  node static/js/shell.test.js

   The two pure helpers of shell.js are the ones worth testing: the
   grouping that decides what the command palette shows, and the
   highlighting that marks the part of a label that matched the query.
   The highlighting has to be right about escaping, because the query
   comes from the keyboard and the label from the database.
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

const source = fs.readFileSync(path.join(__dirname, "shell.js"), "utf8");
const start = source.indexOf("function groupResults");
const end = source.indexOf("let palette = null;");
const helpers = source.slice(start, end);
const Shell = new Function(helpers + "return { groupResults, highlight };")();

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
    check(
        label,
        actual === expected,
        "expected " + JSON.stringify(expected) + ", got " + JSON.stringify(actual)
    );
}

function deepEquals(label, actual, expected) {
    check(
        label,
        JSON.stringify(actual) === JSON.stringify(expected),
        "expected " + JSON.stringify(expected) + ", got " + JSON.stringify(actual)
    );
}

/* ----------------------------------------------------------------------
 * groupResults
 * -------------------------------------------------------------------- */
deepEquals("groupResults returns nothing for an empty list", Shell.groupResults([]), []);

deepEquals("groupResults returns nothing for a missing list", Shell.groupResults(undefined), []);

deepEquals(
    "groupResults keeps the order the palette shows",
    Shell.groupResults([
        { kind: "note", label: "n" },
        { kind: "course", label: "c" },
        { kind: "document", label: "d" },
    ]).map(function (group) { return group.kind; }),
    ["course", "document", "note"]
);

equals(
    "groupResults labels a course group",
    Shell.groupResults([{ kind: "course", label: "c" }])[0].label,
    "Courses"
);

equals(
    "groupResults labels an artefact group",
    Shell.groupResults([{ kind: "artifact", label: "a" }])[0].label,
    "Generated material"
);

equals(
    "groupResults keeps every result of a kind together",
    Shell.groupResults([
        { kind: "quiz", label: "q1" },
        { kind: "note", label: "n1" },
        { kind: "quiz", label: "q2" },
    ])[0].items.length,
    2
);

deepEquals(
    "groupResults puts an unknown kind last instead of dropping it",
    Shell.groupResults([
        { kind: "podcast", label: "p" },
        { kind: "course", label: "c" },
    ]).map(function (group) { return group.kind; }),
    ["course", "podcast"]
);

/* ----------------------------------------------------------------------
 * highlight
 * -------------------------------------------------------------------- */
equals(
    "highlight escapes the text",
    Shell.highlight("<b>hi</b>", "zzz"),
    "&lt;b&gt;hi&lt;/b&gt;"
);
equals(
    "highlight marks the match",
    Shell.highlight("Operating Systems", "systems"),
    "Operating <mark>Systems</mark>"
);
equals(
    "highlight marks every occurrence",
    Shell.highlight("os and OS", "os"),
    "<mark>os</mark> and <mark>OS</mark>"
);
equals("highlight returns the text for an empty query", Shell.highlight("hello", ""), "hello");
equals("highlight returns the text for a blank query", Shell.highlight("hello", "   "), "hello");
equals(
    "highlight escapes the query's own markup",
    Shell.highlight("a <b> c", "<b>"),
    "a <mark>&lt;b&gt;</mark> c"
);
equals(
    "highlight does not treat the query as a regular expression",
    Shell.highlight("c++ notes", "c++"),
    "<mark>c++</mark> notes"
);
equals(
    "highlight matches a query that contains an ampersand",
    Shell.highlight("AT&T history", "&"),
    "AT<mark>&amp;</mark>T history"
);
equals(
    "highlight does not inject markup through the query",
    Shell.highlight("safe", "<img src=x>"),
    "safe"
);

/* ----------------------------------------------------------------------
 * Result
 * -------------------------------------------------------------------- */
console.log("");
console.log(passed + " passed, " + failures.length + " failed");
if (failures.length) {
    process.exit(1);
}
