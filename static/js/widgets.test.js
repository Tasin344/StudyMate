/* ==========================================================================
   Unit tests for the interactive widgets: the flashcard deck and the quiz
   runner.

   Run with:  node static/js/widgets.test.js

   Both scripts are IIFEs that talk to the DOM, so they are executed in a
   sandbox (node:vm) against a small hand-written DOM shim.
   ========================================================================== */

const fs = require("fs");
const path = require("path");
const vm = require("vm");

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

function tick() {
    return new Promise(function (resolve) {
        setImmediate(resolve);
    });
}

/* ----------------------------------------------------------------------
 * A DOM shim: just enough of the DOM for the two widget scripts.
 * -------------------------------------------------------------------- */
class ClassList {
    constructor() {
        this.names = new Set();
    }
    add() {
        Array.prototype.forEach.call(arguments, (name) => this.names.add(name));
    }
    remove() {
        Array.prototype.forEach.call(arguments, (name) => this.names.delete(name));
    }
    toggle(name, force) {
        const has = this.names.has(name);
        const want = force === undefined ? !has : !!force;
        if (want) {
            this.names.add(name);
        } else {
            this.names.delete(name);
        }
        return want;
    }
    contains(name) {
        return this.names.has(name);
    }
}

class Element {
    constructor(tag) {
        this.tagName = String(tag || "div").toUpperCase();
        this.children = [];
        this.listeners = {};
        this.classList = new ClassList();
        this.style = {};
        this.dataset = {};
        this.attributes = {};
        this._text = "";
        this._html = "";
        this.disabled = false;
        this.value = "";
    }
    get textContent() {
        return this._text;
    }
    set textContent(value) {
        this._text = value === null || value === undefined ? "" : String(value);
    }
    get innerHTML() {
        return this._html;
    }
    set innerHTML(value) {
        this._html = value === null || value === undefined ? "" : String(value);
    }
    addEventListener(name, handler) {
        this.listeners[name] = this.listeners[name] || [];
        this.listeners[name].push(handler);
    }
    dispatch(name, event) {
        (this.listeners[name] || []).forEach((handler) => handler(event));
    }
    appendChild(node) {
        this.children.push(node);
        return node;
    }
    remove() {
        this.removed = true;
    }
    contains(node) {
        return node === this || this.children.indexOf(node) !== -1;
    }
    querySelector() {
        return null;
    }
    querySelectorAll() {
        return [];
    }
    closest() {
        return null;
    }
    focus() {
        this.focused = true;
    }
    getAttribute(name) {
        return this.attributes[name] === undefined ? null : this.attributes[name];
    }
    setAttribute(name, value) {
        this.attributes[name] = value;
    }
}

function makeDocument(ids) {
    const byId = {};
    Object.keys(ids).forEach((id) => {
        byId[id] = new Element(ids[id]);
    });
    return {
        listeners: {},
        getElementById(id) {
            return byId[id] || null;
        },
        querySelectorAll() {
            return [];
        },
        addEventListener(name, handler) {
            (this.listeners[name] = this.listeners[name] || []).push(handler);
        },
        dispatch(name, event) {
            (this.listeners[name] || []).forEach((handler) => handler(event));
        },
    };
}

function runScript(file, context) {
    const source = fs.readFileSync(path.join(__dirname, file), "utf8");
    vm.createContext(context);
    vm.runInContext(source, context, { filename: file });
}

function keyEvent(key, target) {
    return {
        key: key,
        target: target,
        defaultPrevented: false,
        preventDefault: function () {
            this.defaultPrevented = true;
        },
    };
}

/* ----------------------------------------------------------------------
 * Flashcards
 * -------------------------------------------------------------------- */
function makeFlashcardSandbox(cards) {
    const doc = makeDocument({
        flashcard: "div",
        cardFront: "h2",
        cardBack: "p",
        cardCounter: "span",
        reviewHint: "p",
        btnMissed: "button",
        btnFlip: "button",
        btnGotIt: "button",
    });

    const sent = [];
    const SM = {
        apiFetch: function (url, options) {
            sent.push(options.body);
            return Promise.resolve({ ok: true });
        },
        toast: function () {},
        escapeHtml: function (value) {
            return value === null || value === undefined ? "" : String(value);
        },
    };

    const context = {
        window: {
            SM: SM,
            SM_FLASHCARDS: {
                reviewUrl: "/api/decks/1/review/",
                cards: cards,
            },
        },
        document: doc,
        console: console,
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        Promise: Promise,
    };

    runScript("flashcards.js", context);

    return { doc: doc, sent: sent };
}

async function testFlashcardCounter() {
    const sandbox = makeFlashcardSandbox([
        { id: "1", front: "One", back: "First" },
        { id: "2", front: "Two", back: "Second" },
        { id: "3", front: "Three", back: "Third" },
    ]);
    const doc = sandbox.doc;
    const counter = doc.getElementById("cardCounter");

    equals("the counter starts on the first card", counter.textContent, "1 / 3");
    equals("the first card is shown", doc.getElementById("cardFront").textContent, "One");

    doc.getElementById("btnGotIt").dispatch("click", {});
    await tick();
    equals("the counter advances after a correct answer", counter.textContent, "2 / 3");
    equals("the next card is shown", doc.getElementById("cardFront").textContent, "Two");

    // A missed card comes back at the end of the queue, so there is one
    // more card to get through than there were.
    doc.getElementById("btnMissed").dispatch("click", {});
    await tick();
    equals("a missed card is counted again", counter.textContent, "3 / 4");
    equals("the missed card goes to the back of the queue", doc.getElementById("cardFront").textContent, "Three");

    doc.getElementById("btnGotIt").dispatch("click", {});
    await tick();
    equals("the counter advances again", counter.textContent, "4 / 4");
    equals("the last card is shown", doc.getElementById("cardFront").textContent, "Two");

    doc.getElementById("btnGotIt").dispatch("click", {});
    await tick();
    equals("the counter says done at the end", counter.textContent, "Done");
    check("the card is hidden once the deck is done", doc.getElementById("flashcard").style.display === "none");
    check("every card was graded", sandbox.sent.length === 4, "graded " + sandbox.sent.length);
}

async function testFlashcardKeyboard() {
    const sandbox = makeFlashcardSandbox([
        { id: "1", front: "One", back: "First" },
        { id: "2", front: "Two", back: "Second" },
    ]);
    const doc = sandbox.doc;
    const card = doc.getElementById("flashcard");

    // The space bar belongs to the focused control: a button uses it to
    // press itself, so the card must not swallow it.
    const button = new Element("button");
    doc.dispatch("keydown", keyEvent(" ", button));
    check("space on a focused button does not flip the card", !card.classList.contains("flipped"));

    // The card has its own handler for the space bar, so the document
    // handler must not flip it a second time.
    doc.dispatch("keydown", keyEvent(" ", card));
    check("space on the card is not handled twice", !card.classList.contains("flipped"));

    // The card's own handler does flip it.
    card.dispatch("keydown", keyEvent(" ", card));
    check("space on the card flips it", card.classList.contains("flipped"));

    // The number keys still grade a card, even from a focused control.
    const before = sandbox.sent.length;
    doc.dispatch("keydown", keyEvent("2", button));
    await tick();
    check("the number keys still grade a card", sandbox.sent.length === before + 1);
    check(
        "the number key grades the card as correct",
        sandbox.sent.length > 0 && sandbox.sent[sandbox.sent.length - 1].was_correct === true
    );
}

/* ----------------------------------------------------------------------
 * Quiz runner
 * -------------------------------------------------------------------- */
function testQuizTimer() {
    const doc = makeDocument({
        quizForm: "form",
        progressBar: "div",
        answerCount: "div",
        submitQuiz: "button",
        quizTimer: "div",
        resultModalEl: "div",
    });

    // A clock the test controls.
    const clock = { now: 1700000000000 };
    const intervals = [];
    let nextHandle = 1;
    const bodies = [];

    const context = {
        window: {
            SM: {
                apiFetch: function (url, options) {
                    bodies.push(options.body);
                    return Promise.reject(new Error("network down"));
                },
                toast: function () {},
                escapeHtml: function (value) {
                    return value === null || value === undefined ? "" : String(value);
                },
            },
            SM_QUIZ: {
                submitUrl: "/api/quizzes/1/submit/",
                timeLimit: 60,
                // The server stamped the attempt five seconds ago.
                startTime: 1700000000000 - 5000,
                serverNow: 1700000000000,
                remaining: 55,
            },
        },
        document: doc,
        console: console,
        Date: { now: function () { return clock.now; } },
        setInterval: function (fn, ms) {
            const handle = nextHandle++;
            intervals.push({ handle: handle, fn: fn, ms: ms });
            return handle;
        },
        clearInterval: function (handle) {
            for (let i = intervals.length - 1; i >= 0; i -= 1) {
                if (intervals[i].handle === handle) intervals.splice(i, 1);
            }
        },
        setTimeout: setTimeout,
        clearTimeout: clearTimeout,
        Promise: Promise,
    };

    runScript("quiz.js", context);

    const timer = doc.getElementById("quizTimer");

    // The countdown starts from the server's clock, not from the full
    // limit, otherwise the browser and the server disagree.
    equals("the timer starts from the server clock", timer.textContent, "0:55");
    check("a timer is running", intervals.length === 1, "intervals " + intervals.length);

    clock.now += 1000;
    intervals[0].fn();
    equals("the timer counts down", timer.textContent, "0:54");

    // A submit that fails must not leave the countdown frozen.
    doc.getElementById("submitQuiz").dispatch("click", { preventDefault: function () {} });

    return tick()
        .then(function () {
            check("the timer is running again after a failed submit", intervals.length === 1,
                "intervals " + intervals.length);
            check("the submit was sent", bodies.length === 1);

            // The reported time covers the whole attempt, including the
            // part that elapsed before the page was loaded.
            equals("the reported time includes the time before the page load",
                bodies[0].time_taken_seconds, 6);
        });
}

/* ----------------------------------------------------------------------
 * Report
 * -------------------------------------------------------------------- */
Promise.resolve()
    .then(testFlashcardCounter)
    .then(testFlashcardKeyboard)
    .then(testQuizTimer)
    .then(function () {
        console.log("");
        if (failures.length) {
            console.log(failures.length + " FAILURE(S):");
            failures.forEach(function (failure) {
                console.log("  - " + failure);
            });
            process.exit(1);
        }
        console.log("All " + passed + " widget tests passed.");
    })
    .catch(function (error) {
        console.log("ERROR  " + (error && error.stack ? error.stack : error));
        process.exit(1);
    });
