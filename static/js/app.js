/* ==========================================================================
   StudyMate AI - shared front-end helpers
   ========================================================================== */

(function () {
    "use strict";

    /* ------------------------------------------------------------------
     * CSRF
     * ---------------------------------------------------------------- */
    function getCookie(name) {
        let value = null;
        document.cookie.split(";").forEach(function (raw) {
            const cookie = raw.trim();
            if (cookie.startsWith(name + "=")) {
                value = decodeURIComponent(cookie.substring(name.length + 1));
            }
        });
        return value;
    }

    const CSRF_TOKEN = getCookie("csrftoken");

    /* ------------------------------------------------------------------
     * API client
     * ---------------------------------------------------------------- */
    function detailMessage(payload) {
        /*
         * Collect the specific reason out of an error response.
         *
         * The API puts the generic text in ``error.message`` and the
         * reason the request was refused in ``error.details`` (and, for
         * the field errors, in the top level of the body as well).
         * Without this the student was told "The request could not be
         * completed." and never learned what was actually wrong.
         */
        if (!payload || typeof payload !== "object") return "";

        const parts = [];
        const push = function (value) {
            if (!value) return;
            const text = Array.isArray(value) ? value.join(" ") : String(value);
            if (text && parts.indexOf(text) === -1) parts.push(text);
        };

        const details = payload.error && payload.error.details;
        if (Array.isArray(details)) {
            details.forEach(push);
        } else if (details && typeof details === "object") {
            Object.keys(details).forEach(function (key) {
                push(details[key]);
            });
        } else {
            push(details);
        }

        // The field errors are also copied to the top level of the body.
        Object.keys(payload).forEach(function (key) {
            if (key === "error" || key === "detail") return;
            push(payload[key]);
        });

        return parts.join(" ");
    }

    async function apiFetch(url, options) {
        const opts = Object.assign(
            { headers: {}, credentials: "same-origin" },
            options || {}
        );

        if (!(opts.body instanceof FormData)) {
            opts.headers["Content-Type"] = "application/json";
            if (opts.body && typeof opts.body !== "string") {
                opts.body = JSON.stringify(opts.body);
            }
        }
        if (CSRF_TOKEN && !opts.headers["X-CSRFToken"]) {
            opts.headers["X-CSRFToken"] = CSRF_TOKEN;
        }

        const response = await fetch(url, opts);

        let payload = null;
        const contentType = response.headers.get("content-type") || "";
        if (contentType.includes("application/json")) {
            payload = await response.json();
        } else {
            payload = await response.text();
        }

        if (!response.ok) {
            const generic = (payload && payload.error && payload.error.message) || "";
            const specific = detailMessage(payload);
            const error = new Error(
                specific && specific !== generic ? specific : generic ||
                    "Something went wrong. Please try again."
            );
            error.status = response.status;
            error.payload = payload;
            throw error;
        }

        return payload;
    }

    /* ------------------------------------------------------------------
     * Rendering helpers
     * ---------------------------------------------------------------- */
    /** Escape text for use in HTML.
     *
     * ``textContent`` -> ``innerHTML`` escapes ``&``, ``<`` and ``>`` but
     * *not* the quote characters, so the result is unsafe inside an
     * attribute value.  The quotes are escaped here as well, which makes
     * the result safe in both element content and attribute contexts.
     */
    function escapeHtml(text) {
        if (text === null || text === undefined) return "";
        const div = document.createElement("div");
        div.textContent = String(text);
        return div.innerHTML
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    let _mdNonceCounter = 0;

    /** Render a small subset of Markdown as safe HTML.
     *
     * The text is escaped first, so the only HTML in the output is what this
     * function itself produces.
     */
    function renderMarkdown(text) {
        if (!text) return "";

        // Pull fenced code blocks out first so their contents are not
        // transformed as Markdown.  The placeholder sits on its own line so
        // the line-based pass below treats it as its own block.  A nonce is
        // included so the marker cannot be forged by the input.
        const nonce = "sm" + (++_mdNonceCounter).toString(36);
        const markerPattern = new RegExp("^SM_BLOCK_" + nonce + "_(\\d+)_END$");
        const placeholderPattern = new RegExp(
            "SMPLACEHOLDER" + nonce + "(\\d+)SMPLACEHOLDER",
            "g"
        );
        const blocks = [];

        let html = escapeHtml(text).replace(/```([\s\S]*?)```/g, function (_match, code) {
            blocks.push(code.trim());
            return "\nSM_BLOCK_" + nonce + "_" + (blocks.length - 1) + "_END\n";
        });

        // Work line by line so lists and paragraphs are grouped properly
        // rather than matched with a fragile regex.
        const lines = html.split("\n");
        const out = [];
        let paragraph = [];
        let listType = null; // "ul" | "ol"
        let listItems = [];

        function flushParagraph() {
            if (paragraph.length) {
                out.push("<p>" + paragraph.join("<br>") + "</p>");
                paragraph = [];
            }
        }

        function flushList() {
            if (listType && listItems.length) {
                out.push("<" + listType + ">" + listItems.join("") + "</" + listType + ">");
            }
            listType = null;
            listItems = [];
        }

        function inline(line) {
            return line
                .replace(/`([^`\n]+)`/g, "<code>$1</code>")
                .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
                .replace(/(^|[\s(])\*([^*\n]+)\*/g, "$1<em>$2</em>");
        }

        lines.forEach(function (line) {
            const trimmed = line.trim();

            if (!trimmed) {
                flushParagraph();
                flushList();
                return;
            }

            // A code-block placeholder becomes its own block.
            const placeholder = trimmed.match(markerPattern);
            if (placeholder) {
                flushParagraph();
                flushList();
                out.push("SMPLACEHOLDER" + nonce + placeholder[1] + "SMPLACEHOLDER");
                return;
            }

            // Headings.
            const heading = trimmed.match(/^(#{1,6})\s+(.+)$/);
            if (heading) {
                flushParagraph();
                flushList();
                const level = Math.min(heading[1].length, 6);
                out.push("<h" + level + ">" + inline(heading[2]) + "</h" + level + ">");
                return;
            }

            // Unordered list item.
            const bullet = trimmed.match(/^[-*+]\s+(.+)$/);
            if (bullet) {
                flushParagraph();
                if (listType !== "ul") {
                    flushList();
                    listType = "ul";
                }
                listItems.push("<li>" + inline(bullet[1]) + "</li>");
                return;
            }

            // Ordered list item.
            const numbered = trimmed.match(/^\d+[.)]\s+(.+)$/);
            if (numbered) {
                flushParagraph();
                if (listType !== "ol") {
                    flushList();
                    listType = "ol";
                }
                listItems.push("<li>" + inline(numbered[1]) + "</li>");
                return;
            }

            // A plain line continues the current paragraph.
            flushList();
            paragraph.push(inline(trimmed));
        });

        flushParagraph();
        flushList();

        html = out.join("");

        // Put the code blocks back.
        html = html.replace(placeholderPattern, function (_match, index) {
            return "<pre><code>" + blocks[Number(index)] + "</code></pre>";
        });

        return html;
    }

    /* ------------------------------------------------------------------
     * Toasts
     * ---------------------------------------------------------------- */
    function toast(message, variant) {
        let container = document.querySelector(".toast-container");
        if (!container) {
            container = document.createElement("div");
            container.className =
                "toast-container position-fixed bottom-0 end-0 p-3";
            container.setAttribute("aria-live", "polite");
            container.setAttribute("aria-atomic", "true");
            document.body.appendChild(container);
        }

        const wrapper = document.createElement("div");
        wrapper.className =
            "toast align-items-center text-bg-" +
            (variant || "dark") +
            " border-0 show";
        wrapper.setAttribute("role", "alert");
        wrapper.innerHTML =
            '<div class="d-flex"><div class="toast-body"></div>' +
            '<button type="button" class="btn-close btn-close-white me-2 m-auto" ' +
            'data-bs-dismiss="toast" aria-label="Close"></button></div>';
        wrapper.querySelector(".toast-body").textContent = message;

        container.appendChild(wrapper);

        // Bootstrap only binds the dismiss button when a Toast instance is
        // created, so without this the little cross does nothing.
        if (window.bootstrap && window.bootstrap.Toast) {
            try {
                window.bootstrap.Toast.getOrCreateInstance(wrapper).show();
            } catch (error) {
                /* the toast still disappears on its own */
            }
        }

        setTimeout(function () {
            wrapper.remove();
        }, 4200);
    }

    /* ------------------------------------------------------------------
     * Confirm helper for destructive actions
     * ---------------------------------------------------------------- */
    function confirmAction(message) {
        return window.confirm(message);
    }

    /* ------------------------------------------------------------------
     * Public API
     * ---------------------------------------------------------------- */
    window.SM = {
        apiFetch: apiFetch,
        escapeHtml: escapeHtml,
        renderMarkdown: renderMarkdown,
        toast: toast,
        confirmAction: confirmAction
    };

    /* ------------------------------------------------------------------
     * Global behaviours
     * ---------------------------------------------------------------- */
    document.addEventListener("DOMContentLoaded", function () {
        // Auto-dismiss Bootstrap alerts.
        document.querySelectorAll(".alert").forEach(function (alert) {
            if (window.bootstrap && window.bootstrap.Alert) {
                window.bootstrap.Alert.getOrCreateInstance(alert);
            }
        });

        // Confirm destructive links/buttons that declare data-confirm.
        document.querySelectorAll("[data-confirm]").forEach(function (element) {
            element.addEventListener("click", function (event) {
                if (!confirmAction(element.dataset.confirm)) {
                    event.preventDefault();
                }
            });

            // A form can also be submitted without a click - by pressing
            // Enter in one of its fields - so the confirmation has to be
            // asked for there as well.
            if (element.tagName === "FORM") {
                element.addEventListener("submit", function (event) {
                    if (!confirmAction(element.dataset.confirm)) {
                        event.preventDefault();
                    }
                });
            }
        });

        // Keep the streak counter fresh.
        const streak = document.getElementById("streakCount");
        if (streak) {
            const value = parseInt(streak.textContent || "0", 10);
            streak.textContent = isNaN(value) ? "0" : value;
        }
    });
/* Animated counters for stat values */
(function () {
    "use strict";
    function animate(el) {
        const raw = (el.textContent || "").trim();
        const match = raw.match(/^(\d+(?:\.\d+)?)(.*)$/);
        if (!match) return;
        const target = parseFloat(match[1]);
        const suffix = match[2];
        if (isNaN(target) || target === 0) return;
        const duration = 700;
        const start = performance.now();
        function step(now) {
            const t = Math.min(1, (now - start) / duration);
            const eased = 1 - Math.pow(1 - t, 3);
            const val = target * eased;
            el.textContent = (Number.isInteger(target) ? Math.round(val) : val.toFixed(1)) + suffix;
            if (t < 1) requestAnimationFrame(step);
        }
        el.textContent = "0" + suffix;
        requestAnimationFrame(step);
    }
    document.addEventListener("DOMContentLoaded", function () {
        document.querySelectorAll(".stat-value").forEach(animate);
    });
})();

/* 3D tilt on hover for hero and stat cards */
(function () {
    "use strict";
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    function tilt(el, strength) {
        strength = strength || 8;
        el.style.transformStyle = "preserve-3d";
        el.style.perspective = "800px";
        el.addEventListener("mousemove", function (e) {
            const rect = el.getBoundingClientRect();
            const x = (e.clientX - rect.left) / rect.width - 0.5;
            const y = (e.clientY - rect.top) / rect.height - 0.5;
            el.style.transform = "rotateY(" + (x * strength) + "deg) rotateX(" + (-y * strength) + "deg) translateZ(0)";
        });
        el.addEventListener("mouseleave", function () {
            el.style.transform = "rotateY(0deg) rotateX(0deg)";
        });
    }

    document.addEventListener("DOMContentLoaded", function () {
        document.querySelectorAll(".course-hero").forEach(function (el) { tilt(el, 6); });
        document.querySelectorAll(".stat-card").forEach(function (el) { tilt(el, 10); });
    });
})();
})();
