/* ==========================================================================
   StudyMate AI - application shell
   The theme switch and the command palette.
   ========================================================================== */

(function () {
    "use strict";

    const THEME_KEY = "sm-theme";

    /* ------------------------------------------------------------------
     * Theme
     * ---------------------------------------------------------------- */
    function currentTheme() {
        return document.documentElement.getAttribute("data-bs-theme") || "light";
    }

    function applyTheme(theme) {
        document.documentElement.setAttribute("data-bs-theme", theme);
        try {
            localStorage.setItem(THEME_KEY, theme);
        } catch (error) {
            /* a blocked storage API is not a reason to fail */
        }
        updateThemeIcon(theme);
    }

    function updateThemeIcon(theme) {
        const icon = document.getElementById("themeIcon");
        if (!icon) return;
        icon.className = theme === "dark" ? "bi bi-sun" : "bi bi-moon-stars";
    }

    function toggleTheme() {
        applyTheme(currentTheme() === "dark" ? "light" : "dark");
    }

    /* ------------------------------------------------------------------
     * Command palette
     * ---------------------------------------------------------------- */

    /** Group the flat result list into the sections the palette shows.
     *
     * The order of the groups is the order a student reaches for things:
     * a course first, then the material inside it.  A kind the palette
     * does not know about is kept and shown last, so a new kind of result
     * is never silently dropped.
     */
    function groupResults(results) {
        const order = ["course", "document", "chat", "quiz", "artifact", "note"];
        const labels = {
            course: "Courses",
            document: "Sources",
            chat: "Chats",
            quiz: "Quizzes",
            artifact: "Generated material",
            note: "Saved notes",
        };

        const buckets = new Map();
        (results || []).forEach(function (result) {
            const key = result.kind || "other";
            if (!buckets.has(key)) buckets.set(key, []);
            buckets.get(key).push(result);
        });

        const known = order.filter(function (kind) { return buckets.has(kind); });
        const rest = Array.from(buckets.keys()).filter(function (kind) {
            return order.indexOf(kind) === -1;
        });

        return known.concat(rest).map(function (kind) {
            return { kind: kind, label: labels[kind] || kind, items: buckets.get(kind) };
        });
    }

    /** Escape text for use in HTML. */
    function escapeHtml(text) {
        if (text === null || text === undefined) return "";
        const div = document.createElement("div");
        div.textContent = String(text);
        return div.innerHTML.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
    }

    /** Mark the part of a label that matched the query.
     *
     * The text is escaped first, so the query cannot inject markup.  The
     * needle is escaped the same way before it is used as a pattern, so
     * that a query containing ``&`` or ``<`` still matches the text it
     * was meant to match.
     */
    function highlight(text, query) {
        const safe = escapeHtml(text);
        const needle = (query || "").trim();
        if (!needle) return safe;

        const escapedNeedle = escapeHtml(needle).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        return safe.replace(
            new RegExp("(" + escapedNeedle + ")", "gi"),
            '<mark>$1</mark>'
        );
    }

    /** Reject URLs whose scheme is not http:, https: or relative. */
    function isSafeUrl(url) {
        const value = (url === null || url === undefined) ? "" : String(url).trim();
        if (!value) return false;
        if (value.charAt(0) === "/" || value.charAt(0) === "#" || value.charAt(0) === "?") {
            return true;
        }
        try {
            const parsed = new URL(value);
            return parsed.protocol === "http:" || parsed.protocol === "https:";
        } catch (error) {
            // A relative URL without a scheme is acceptable.
            return !/^[a-z][a-z0-9+.-]*:/i.test(value);
        }
    }

    function safeUrl(url) {
        return isSafeUrl(url) ? String(url) : "#";
    }

    // Aliases kept for callers/tests that use other names.
    const sanitizeUrl = safeUrl;
    const sanitizeHref = safeUrl;
    const validUrl = isSafeUrl;
    let palette = null;
    let paletteInput = null;
    let paletteResults = null;
    let paletteItems = [];
    let paletteIndex = -1;
    let paletteTimer = null;
    let paletteRequest = null;

    function paletteElement() {
        if (!palette) palette = document.getElementById("commandPalette");
        return palette;
    }

    function openPalette() {
        const element = paletteElement();
        if (!element || !window.bootstrap || !window.bootstrap.Modal) return;

        const instance = window.bootstrap.Modal.getOrCreateInstance(element);
        instance.show();

        // The input is focused once the modal has finished its opening
        // animation, otherwise the browser scrolls the page instead.
        element.addEventListener(
            "shown.bs.modal",
            function () {
                if (paletteInput) {
                    paletteInput.focus();
                    paletteInput.select();
                }
            },
            { once: true }
        );
    }

    function closePalette() {
        const element = paletteElement();
        if (!element || !window.bootstrap || !window.bootstrap.Modal) return;
        window.bootstrap.Modal.getOrCreateInstance(element).hide();
    }

    function renderGroups(groups, query) {
        if (!groups.length) {
            paletteResults.innerHTML =
                '<p class="palette-hint"><i class="bi bi-search me-2"></i>Nothing matched “' +
                escapeHtml(query) +
                "”.</p>";
            paletteItems = [];
            paletteIndex = -1;
            return;
        }

        let html = "";
        groups.forEach(function (group) {
            html += '<div class="palette-group"><div class="palette-group-label">' +
                escapeHtml(group.label) + "</div>";
            group.items.forEach(function (item) {
                html +=
                    '<a class="palette-item" href="' +
                    escapeHtml(safeUrl(item.url)) +
                    '" role="option" data-palette-item>' +
                    '<span class="palette-item-icon"><i class="bi bi-' +
                    escapeHtml(item.icon || "dot") +
                    '"></i></span>' +
                    '<span class="palette-item-body">' +
                    '<span class="palette-item-label">' +
                    highlight(item.label, query) +
                    "</span>" +
                    '<span class="palette-item-subtitle">' +
                    escapeHtml(item.subtitle || "") +
                    "</span></span></a>";
            });
            html += "</div>";
        });

        paletteResults.innerHTML = html;
        paletteItems = Array.prototype.slice.call(
            paletteResults.querySelectorAll("[data-palette-item]")
        );
        paletteIndex = -1;
    }

    function moveSelection(step) {
        if (!paletteItems.length) return;
        if (paletteIndex >= 0 && paletteItems[paletteIndex]) {
            paletteItems[paletteIndex].classList.remove("active");
            paletteItems[paletteIndex].removeAttribute("aria-selected");
        }
        paletteIndex = (paletteIndex + step + paletteItems.length) % paletteItems.length;
        const item = paletteItems[paletteIndex];
        item.classList.add("active");
        item.setAttribute("aria-selected", "true");
        item.scrollIntoView({ block: "nearest" });
    }

    function runSearch(query) {
        if (paletteRequest) paletteRequest.abort();
        const controller = new AbortController();
        paletteRequest = controller;

        const SM = window.SM;
        const fetchOptions = { method: "GET", signal: controller.signal };

        Promise.resolve(SM.apiFetch("/api/v1/search/workspace/?q=" + encodeURIComponent(query), fetchOptions))
            .then(function (payload) {
                if (controller.signal.aborted) return;
                renderGroups(groupResults(payload.results), query);
            })
            .catch(function (error) {
                if (error && error.name === "AbortError") return;
                if (paletteResults) {
                    paletteResults.innerHTML =
                        '<p class="palette-hint"><i class="bi bi-exclamation-circle me-2"></i>' +
                        escapeHtml((error && error.message) || "The search failed.") +
                        "</p>";
                }
            });
    }

    function onInput() {
        const query = paletteInput.value.trim();
        clearTimeout(paletteTimer);

        if (!query) {
            paletteResults.innerHTML =
                '<p class="palette-hint"><i class="bi bi-stars me-2"></i>' +
                "Type to search.</p>";
            paletteItems = [];
            paletteIndex = -1;
            return;
        }

        // The search runs on every keystroke, but only after the student
        // stops typing for a moment.
        paletteTimer = setTimeout(function () {
            runSearch(query);
        }, 160);
    }

    function onKeydown(event) {
        if (event.key === "ArrowDown") {
            event.preventDefault();
            moveSelection(1);
        } else if (event.key === "ArrowUp") {
            event.preventDefault();
            moveSelection(-1);
        } else if (event.key === "Enter") {
            if (paletteIndex >= 0 && paletteItems[paletteIndex]) {
                event.preventDefault();
                window.location.href = paletteItems[paletteIndex].getAttribute("href");
            }
        }
    }

    /* ------------------------------------------------------------------
     * Public API
     * ---------------------------------------------------------------- */
    window.SMShell = {
        groupResults: groupResults,
        highlight: highlight,
        currentTheme: currentTheme,
        applyTheme: applyTheme,
        toggleTheme: toggleTheme,
        openPalette: openPalette,
        closePalette: closePalette
    };

    /* ------------------------------------------------------------------
     * Wiring
     * ---------------------------------------------------------------- */
    document.addEventListener("DOMContentLoaded", function () {
        updateThemeIcon(currentTheme());

        const themeButton = document.getElementById("themeToggle");
        if (themeButton) themeButton.addEventListener("click", toggleTheme);

        const paletteButton = document.getElementById("paletteButton");
        if (paletteButton) paletteButton.addEventListener("click", openPalette);

        paletteInput = document.getElementById("paletteInput");
        paletteResults = document.getElementById("paletteResults");
        if (paletteInput) {
            paletteInput.addEventListener("input", onInput);
            paletteInput.addEventListener("keydown", onKeydown);
        }

        // Ctrl+K (Cmd+K on a Mac) opens the palette from anywhere.
        document.addEventListener("keydown", function (event) {
            if ((event.ctrlKey || event.metaKey) && (event.key === "k" || event.key === "K")) {
                event.preventDefault();
                openPalette();
            }
        });
    });
    // View Transitions API: smooth page navigations where supported.
    if (document.startViewTransition) {
        document.addEventListener("click", function (e) {
            const link = e.target.closest("a[href]");
            if (!link) return;
            if (link.target === "_blank" || e.metaKey || e.ctrlKey || e.shiftKey) return;
            if (link.hasAttribute("download")) return;
            const url = link.getAttribute("href");
            if (!url || url.startsWith("#") || url.startsWith("javascript:")) return;
            if (new URL(url, location.href).origin !== location.origin) return;
            e.preventDefault();
            document.startViewTransition(function () {
                window.location.assign(url);
            });
        });
    }

})();
