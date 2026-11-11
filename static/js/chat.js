/* ==========================================================================
   AI tutor chat: ask, render answers with citations, preview, feedback
   ========================================================================== */

(function () {
    "use strict";

    const config = window.SM_CHAT;
    if (!config) return;

    const SM = window.SM;

    const form = document.getElementById("askForm");
    const input = document.getElementById("questionInput");
    const sendButton = document.getElementById("sendButton");
    const messagesBox = document.getElementById("chatMessages");
    const styleSelect = document.getElementById("answerStyle");
    const languageSelect = document.getElementById("language");
    const webSearchButton = document.getElementById("webSearchButton");
    const citationModalEl = document.getElementById("citationModal");

    let citationModal = null;
    if (citationModalEl && window.bootstrap) {
        citationModal = window.bootstrap.Modal.getOrCreateInstance(citationModalEl);
    }

    let pendingQuestion = "";
    let busy = false;

    /* ------------------------------------------------------------------
     * Rendering
     * ---------------------------------------------------------------- */
    function scrollToBottom() {
        if (messagesBox) messagesBox.scrollTop = messagesBox.scrollHeight;
    }

    function renderExisting() {
        if (!messagesBox) return;
        messagesBox.querySelectorAll("[data-content]").forEach(function (node) {
            const messageId = node.closest("[data-message-id]").dataset.messageId;
            if (messageId && !node.dataset.rendered) {
                node.innerHTML = SM.renderMarkdown(node.textContent);
                node.dataset.rendered = "1";
            }
        });
        scrollToBottom();
    }

    function messageHtml(role, content, options) {
        options = options || {};
        const isUser = role === "user";
        const icon = isUser ? "bi-person" : "bi-stars";

        let banner = "";
        if (options.status === "not_found") {
            banner =
                '<div class="not-found-banner mb-2"><i class="bi bi-exclamation-circle me-1"></i>' +
                "This answer was not found in your uploaded material.</div>";
        } else if (options.status === "web_source") {
            banner =
                '<div class="web-source-banner mb-2"><i class="bi bi-globe me-1"></i>' +
                "The part below comes from <strong>external web sources</strong>, " +
                "not from your course material.</div>";
        }

        const citations = (options.citations || [])
            .map(function (citation) {
                const similarity =
                    citation.similarity !== null && citation.similarity !== undefined
                        ? ' <span class="similarity">' +
                          Math.round(citation.similarity * 100) +
                          "%</span>"
                        : "";
                return (
                    '<span class="citation-chip" role="button" tabindex="0" data-citation-id="' +
                    SM.escapeHtml(citation.id) +
                    '" data-reference="' +
                    SM.escapeHtml(citation.reference || "") +
                    '"><i class="bi bi-file-earmark-text" aria-hidden="true"></i> ' +
                    SM.escapeHtml(citation.document_title || "Source") +
                    " p." + (citation.page_number || 1) + similarity + "</span>"
                );
            })
            .join("");

        const citationBlock = citations
            ? '<div class="mt-2 d-flex flex-wrap gap-1" data-citations>' + citations + "</div>"
            : "";

        const footer = isUser
            ? ""
            : '<div class="d-flex align-items-center gap-2 mt-2">' +
              '<div class="btn-group btn-group-sm">' +
              '<button class="btn btn-outline-secondary" data-feedback="helpful" data-message-id="' +
              (options.messageId || "") +
              '" title="Helpful"><i class="bi bi-hand-thumbs-up"></i></button>' +
              '<button class="btn btn-outline-secondary" data-feedback="not_helpful" data-message-id="' +
              (options.messageId || "") +
              '" title="Not helpful"><i class="bi bi-hand-thumbs-down"></i></button>' +
              "</div>" +
              (options.similarity
                  ? '<span class="text-body-secondary small">match ' +
                    options.similarity.toFixed(2) +
                    "</span>"
                  : "") +
              '<button class="btn btn-sm btn-outline-secondary ms-auto" data-save-note="' +
              (options.messageId || "") +
              '"><i class="bi bi-bookmark me-1"></i>Save</button>' +
              "</div>";

        return (
            '<div class="message message-' + role + '">' +
            '<div class="message-avatar"><i class="bi ' + icon + '"></i></div>' +
            '<div class="message-body">' +
            banner +
            '<div class="message-bubble">' + content + "</div>" +
            citationBlock +
            footer +
            "</div></div>"
        );
    }

    function showThinking() {
        if (!messagesBox) return;
        const node = document.createElement("div");
        node.className = "message message-assistant";
        node.id = "thinkingMessage";
        node.innerHTML =
            '<div class="message-avatar"><i class="bi bi-stars"></i></div>' +
            '<div class="message-body"><div class="message-bubble text-body-secondary">' +
            '<span class="thinking-dots"><span></span><span></span><span></span></span> ' +
            "Searching your material…</div></div>";
        messagesBox.appendChild(node);
        scrollToBottom();
    }

    function removeThinking() {
        const node = document.getElementById("thinkingMessage");
        if (node) node.remove();
    }

    /* ------------------------------------------------------------------
     * Asking
     * ---------------------------------------------------------------- */
    let typingFrame = null;

    function cancelTyping() {
        if (typingFrame !== null) {
            cancelAnimationFrame(typingFrame);
            typingFrame = null;
        }
    }

    async function ask(question, allowWebSearch) {
        if (busy) return;
        cancelTyping();
        busy = true;
        if (sendButton) sendButton.disabled = true;
        if (webSearchButton) webSearchButton.style.display = "none";

        const userNode = document.createElement("div");
        userNode.innerHTML = messageHtml("user", SM.renderMarkdown(question));
        if (messagesBox) messagesBox.appendChild(userNode);
        scrollToBottom();

        showThinking();

        try {
            const result = await SM.apiFetch(config.askUrl, {
                method: "POST",
                body: {
                    question: question,
                    course: config.courseId,
                    answer_style: styleSelect ? styleSelect.value : "simple",
                    language: languageSelect ? languageSelect.value : "en",
                    allow_web_search: !!allowWebSearch
                }
            });

            removeThinking();

            const answer = result.answer;
            const node = document.createElement("div");
            node.dataset.messageId = answer.id;
            if (messagesBox) messagesBox.appendChild(node);
            scrollToBottom();

            // Reveal the answer progressively for a "streaming" feel.
            const fullHtml = messageHtml("assistant", SM.renderMarkdown(answer.content), {
                status: answer.answer_status,
                citations: answer.citations || [],
                similarity: answer.top_similarity,
                messageId: answer.id
            });
            // First paint an empty bubble, then type the markdown in.
            node.innerHTML = messageHtml("assistant", "", {
                status: answer.answer_status,
                citations: [],
                similarity: answer.top_similarity,
                messageId: answer.id
            });
            const body = node.querySelector(".message-body");
            const target = answer.content;
            let i = 0;
            const step = () => {
                if (!node.isConnected) {
                    typingFrame = null;
                    return;
                }
                if (i >= target.length) {
                    node.innerHTML = fullHtml;
                    scrollToBottom();
                    typingFrame = null;
                    return;
                }
                i = Math.min(target.length, i + 4);
                if (body && body.isConnected) body.textContent = target.slice(0, i);
                scrollToBottom();
                typingFrame = requestAnimationFrame(step);
            };
            typingFrame = requestAnimationFrame(step);

            // Offer the web fallback when the material had no answer.
            if (result.not_found) {
                pendingQuestion = question;
                if (webSearchButton) webSearchButton.style.display = "";
            }
        } catch (error) {
            removeThinking();
            const node = document.createElement("div");
            node.innerHTML = messageHtml(
                "assistant",
                '<div class="text-danger"><i class="bi bi-exclamation-triangle me-1"></i>' +
                    SM.escapeHtml(error.message) +
                    "</div>"
            );
            if (messagesBox) messagesBox.appendChild(node);
            scrollToBottom();
            SM.toast(error.message, "danger");
        } finally {
            busy = false;
            if (sendButton) sendButton.disabled = false;
            if (input) input.focus();
        }
    }

    if (form) {
        form.addEventListener("submit", function (event) {
            event.preventDefault();
            const question = (input.value || "").trim();
            if (!question) return;
            input.value = "";
            ask(question, false);
        });
    }

    if (input) {
        input.addEventListener("keydown", function (event) {
            if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
                event.preventDefault();
                form.dispatchEvent(new Event("submit"));
            }
        });
    }

    if (webSearchButton) {
        webSearchButton.addEventListener("click", function () {
            const question = pendingQuestion;
            pendingQuestion = "";
            webSearchButton.style.display = "none";
            if (question) ask(question, true);
        });
    }

    /* ------------------------------------------------------------------
     * Citation preview
     * ---------------------------------------------------------------- */
    document.addEventListener("click", async function (event) {
        const chip = event.target.closest("[data-citation-id]");
        if (!chip) return;

        event.preventDefault();
        const citationId = chip.dataset.citationId;

        const titleNode = document.getElementById("citationTitle");
        const metaNode = document.getElementById("citationMeta");
        const bodyNode = document.getElementById("citationBody");
        if (!titleNode || !metaNode || !bodyNode) return;

        titleNode.textContent = "Source passage";
        metaNode.textContent = chip.dataset.reference || "";
        bodyNode.innerHTML =
            '<div class="text-body-secondary"><span class="spinner-border spinner-border-sm me-2"></span>Loading…</div>';

        if (citationModal) citationModal.show();

        try {
            const result = await SM.apiFetch(
                config.citationUrl + "?citation=" + encodeURIComponent(citationId),
                { method: "GET" }
            );
            titleNode.textContent = result.document_title || "Source passage";
            metaNode.innerHTML =
                SM.escapeHtml(result.reference || "") +
                ' · <span class="badge-soft">' +
                Math.round((result.similarity || 0) * 100) +
                "% match</span>";
            bodyNode.textContent = result.page_text || result.snippet || "";
        } catch (error) {
            bodyNode.innerHTML =
                '<div class="text-danger">' + SM.escapeHtml(error.message) + "</div>";
        }
    });

    document.addEventListener("keydown", function (event) {
        const chip = event.target.closest("[data-citation-id]");
        if (chip && (event.key === "Enter" || event.key === " ")) {
            event.preventDefault();
            chip.click();
        }
    });

    /* ------------------------------------------------------------------
     * Feedback
     * ---------------------------------------------------------------- */
    document.addEventListener("click", async function (event) {
        const button = event.target.closest("[data-feedback]");
        if (!button) return;

        const messageId = button.dataset.messageId;
        const rating = button.dataset.feedback;

        try {
            await SM.apiFetch(config.feedbackUrl, {
                method: "POST",
                body: { message: messageId, rating: rating }
            });

            const group = button.closest(".btn-group");
            if (group) {
                group.querySelectorAll("button").forEach(function (other) {
                    other.classList.remove("btn-success", "btn-danger");
                    other.classList.add("btn-outline-secondary");
                });
            }
            button.classList.remove("btn-outline-secondary");
            button.classList.add(rating === "helpful" ? "btn-success" : "btn-danger");
            SM.toast(
                rating === "helpful" ? "Thanks for the feedback!" : "Thanks — we'll use that to improve.",
                "success"
            );
        } catch (error) {
            SM.toast(error.message, "danger");
        }
    });

    /* ------------------------------------------------------------------
     * Save an answer to notes
     * ---------------------------------------------------------------- */
    document.addEventListener("click", async function (event) {
        const button = event.target.closest("[data-save-note]");
        if (!button) return;

        const messageId =
            button.dataset.saveNote ||
            (button.closest("[data-message-id]") || {}).dataset?.messageId;
        if (!messageId) return;

        button.disabled = true;
        try {
            await SM.apiFetch(config.saveNoteUrl, {
                method: "POST",
                body: { message: messageId }
            });
            SM.toast("Saved to your notes.", "success");
            button.innerHTML = '<i class="bi bi-bookmark-check me-1"></i>Saved';
        } catch (error) {
            button.disabled = false;
            SM.toast(error.message, "danger");
        }
    });

    /* ------------------------------------------------------------------
     * Init
     * ---------------------------------------------------------------- */
    if (typeof window.addEventListener === "function") {
        window.addEventListener("pagehide", cancelTyping);
        window.addEventListener("beforeunload", cancelTyping);
    }
    renderExisting();
})();
