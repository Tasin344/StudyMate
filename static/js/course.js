/* ==========================================================================
   Course workspace: upload, status polling, generation, search, weak topics
   ========================================================================== */

(function () {
    "use strict";

    const config = window.SM_COURSE;
    if (!config) return;

    const SM = window.SM;

    /* ------------------------------------------------------------------
     * Upload
     * ---------------------------------------------------------------- */
    const dropZone = document.getElementById("dropZone");
    const fileInput = document.getElementById("fileInput");
    const uploadList = document.getElementById("uploadList");

    if (dropZone && fileInput) {
        dropZone.addEventListener("click", function () {
            fileInput.click();
        });
        dropZone.addEventListener("keydown", function (event) {
            if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                fileInput.click();
            }
        });

        ["dragenter", "dragover"].forEach(function (name) {
            dropZone.addEventListener(name, function (event) {
                event.preventDefault();
                dropZone.classList.add("dragover");
            });
        });
        ["dragleave", "drop"].forEach(function (name) {
            dropZone.addEventListener(name, function (event) {
                event.preventDefault();
                dropZone.classList.remove("dragover");
            });
        });

        dropZone.addEventListener("drop", function (event) {
            const files = event.dataTransfer && event.dataTransfer.files;
            if (files && files.length) uploadFile(files[0]);
        });

        fileInput.addEventListener("change", function () {
            if (fileInput.files && fileInput.files.length) {
                uploadFile(fileInput.files[0]);
            }
            fileInput.value = "";
        });
    }

    async function uploadFile(file) {
        const formData = new FormData();
        formData.append("course", config.courseId);
        formData.append("file", file);

        const row = document.createElement("div");
        row.className = "doc-row";
        // The row carries the same hooks as a server-rendered one, so
        // ``updateDocumentRow`` can find it and update it.
        row.dataset.documentId = "";
        row.innerHTML =
            '<div class="flex-grow-1 min-w-0">' +
            '<div class="fw-medium text-truncate"></div>' +
            '<div class="text-body-secondary small">Uploading…</div>' +
            '<div class="progress progress-thin mt-1 d-none" data-progress-bar>' +
            '<div class="progress-bar" style="width: 0%"></div></div></div>' +
            '<span class="status-pill status-pending" data-status>' +
            '<i class="bi bi-clock"></i> Pending</span>';
        row.querySelector(".fw-medium").textContent = file.name;
        if (uploadList) uploadList.appendChild(row);

        try {
            const result = await SM.apiFetch(config.uploadUrl, {
                method: "POST",
                body: formData
            });
            row.dataset.documentId = result.id;
            row.querySelector(".text-body-secondary").textContent = "Queued for processing";
            SM.toast("Uploaded " + file.name + ". Indexing now.", "success");
            pollDocument(result.id);
        } catch (error) {
            row.querySelector(".text-body-secondary").textContent = error.message;
            row.querySelector(".text-body-secondary").classList.add("text-danger");
            SM.toast(error.message, "danger");
        }
    }

    /* ------------------------------------------------------------------
     * Document status polling
     * ---------------------------------------------------------------- */
    const pollIntervals = new Set();

    function clearPollIntervals() {
        pollIntervals.forEach(function (handle) {
            clearInterval(handle);
        });
        pollIntervals.clear();
    }

    window.addEventListener("pagehide", clearPollIntervals);
    window.addEventListener("beforeunload", clearPollIntervals);
    window.addEventListener("popstate", clearPollIntervals);
    window.addEventListener("hashchange", clearPollIntervals);

    function pollDocument(documentId) {
        const interval = setInterval(async function () {
            try {
                const status = await SM.apiFetch(
                    config.documentStatusUrl.replace("{id}", documentId),
                    { method: "GET" }
                );
                updateDocumentRow(documentId, status);
                if (status.status === "ready" || status.status === "failed") {
                    clearInterval(interval);
                    pollIntervals.delete(interval);
                    if (status.status === "ready") {
                        SM.toast("Document indexed and ready to use.", "success");
                    } else {
                        SM.toast(
                            "Processing failed: " + (status.status_message || "unknown error"),
                            "danger"
                        );
                    }
                    setTimeout(function () {
                        window.location.reload();
                    }, 1200);
                }
            } catch (error) {
                clearInterval(interval);
                pollIntervals.delete(interval);
            }
        }, 2000);
        pollIntervals.add(interval);
    }

    function updateDocumentRow(documentId, status) {
        const row = document.querySelector('[data-document-id="' + CSS.escape(documentId) + '"]');
        if (!row) return;

        const badge = row.querySelector("[data-status]");
        if (badge) {
            badge.className = "status-pill status-" + status.status;
            const icon = status.status === "ready" ? "check-circle" : status.status === "failed" ? "x-circle" : "clock";
            badge.textContent = "";
            const iconEl = document.createElement("i");
            iconEl.className = "bi bi-" + icon;
            badge.appendChild(iconEl);
            badge.appendChild(document.createTextNode(" " + status.status_display));
        }

        const bar = row.querySelector("[data-progress-bar]");
        if (bar && status.status !== "ready" && status.status !== "failed") {
            bar.classList.remove("d-none");
            bar.querySelector(".progress-bar").style.width = (Number(status.progress) || 0) + "%";
        }
    }

    // Documents that are still being processed when the page is opened are
    // polled as well.  Without this a document stayed "Pending" until the
    // student refreshed the page by hand.
    document.querySelectorAll("[data-document-id]").forEach(function (row) {
        const badge = row.querySelector("[data-status]");
        if (!badge) return;
        const status = (badge.className.match(/status-([a-z]+)/) || [])[1];
        if (status === "pending" || status === "processing") {
            pollDocument(row.dataset.documentId);
        }
    });

    /* ------------------------------------------------------------------
     * Delete a document
     * ---------------------------------------------------------------- */
    document.querySelectorAll("[data-delete-document]").forEach(function (button) {
        button.addEventListener("click", async function () {
            const id = button.dataset.deleteDocument;
            if (!SM.confirmAction("Delete this document and its indexed content?")) return;

            button.disabled = true;
            try {
                await SM.apiFetch(config.deleteUrl.replace("{id}", id), { method: "DELETE" });
                const row = document.querySelector('[data-document-id="' + CSS.escape(id) + '"]');
                if (row) row.remove();
                SM.toast("Document deleted.", "success");
            } catch (error) {
                button.disabled = false;
                SM.toast(error.message, "danger");
            }
        });
    });

    /* ------------------------------------------------------------------
     * Generate study tools
     * ---------------------------------------------------------------- */
    const generateStatus = document.getElementById("generateStatus");

    document.querySelectorAll("[data-generate]").forEach(function (button) {
        button.addEventListener("click", async function () {
            const kind = button.dataset.generate;
            const url = config.generateUrls[kind];
            if (!url) return;

            const original = button.innerHTML;
            button.disabled = true;
            button.innerHTML =
                '<span class="spinner-border spinner-border-sm me-2" role="status"></span>Generating…';

            const payload = { course: config.courseId };
            if (kind === "quiz") payload.count = 10;
            if (kind === "flashcards") payload.count = 15;
            if (kind === "viva") payload.count = 10;

            try {
                const result = await SM.apiFetch(url, {
                    method: "POST",
                    body: payload
                });
                SM.toast("Generated " + kind + ".", "success");
                window.location.reload();
            } catch (error) {
                button.disabled = false;
                button.innerHTML = original;
                SM.toast(error.message, "danger");
            }
        });
    });

    /* ------------------------------------------------------------------
     * Practice weak topics
     * ---------------------------------------------------------------- */
    const practiceButton = document.getElementById("practiceWeakTopics");
    if (practiceButton) {
        practiceButton.addEventListener("click", async function () {
            const original = practiceButton.innerHTML;
            practiceButton.disabled = true;
            practiceButton.innerHTML =
                '<span class="spinner-border spinner-border-sm me-1" role="status"></span>Building quiz…';

            try {
                const quiz = await SM.apiFetch(config.practiceWeakUrl, {
                    method: "POST",
                    body: { course: config.courseId, count: 8 }
                });
                if (!quiz || !quiz.id) {
                    practiceButton.disabled = false;
                    practiceButton.innerHTML = original;
                    SM.toast("Could not open the practice quiz.", "danger");
                    return;
                }
                window.location.href = "/quizzes/" + quiz.id + "/take/";
            } catch (error) {
                practiceButton.disabled = false;
                practiceButton.innerHTML = original;
                SM.toast(error.message, "danger");
            }
        });
    }

    /* ------------------------------------------------------------------
     * Find in my material
     * ---------------------------------------------------------------- */
    const searchInput = document.getElementById("materialSearch");
    const searchButton = document.getElementById("materialSearchBtn");
    const searchResults = document.getElementById("materialResults");

    async function runSearch() {
        const query = (searchInput.value || "").trim();
        if (!query) return;

        searchResults.innerHTML =
            '<div class="text-body-secondary small"><span class="spinner-border spinner-border-sm me-2"></span>Searching…</div>';

        try {
            const result = await SM.apiFetch(
                config.searchUrl + "?q=" + encodeURIComponent(query) +
                "&course=" + config.courseId,
                { method: "GET" }
            );

            const results = result?.results || [];
            if (!results.length) {
                searchResults.innerHTML =
                    '<p class="text-body-secondary small mb-0">No passages in this course matched that.</p>';
                return;
            }

            searchResults.innerHTML = results
                .map(function (item) {
                    return (
                        '<div class="border-bottom py-2">' +
                        '<div class="d-flex justify-content-between gap-2">' +
                        '<span class="badge-soft small text-truncate">' +
                        SM.escapeHtml(item.document_title) +
                        " · " + SM.escapeHtml(item.page_label) + " " + SM.escapeHtml(String(item.page_number)) +
                        "</span>" +
                        '<span class="text-body-secondary small">' +
                        SM.escapeHtml(String(Math.round(item.similarity * 100))) + "%</span>" +
                        "</div>" +
                        '<div class="small text-body-secondary mt-1">' +
                        SM.escapeHtml((item.snippet || "").slice(0, 220)) +
                        "…</div></div>"
                    );
                })
                .join("");
        } catch (error) {
            searchResults.innerHTML =
                '<p class="text-danger small mb-0">' + SM.escapeHtml(error.message) + "</p>";
        }
    }

    if (searchButton) searchButton.addEventListener("click", runSearch);
    if (searchInput) {
        searchInput.addEventListener("keydown", function (event) {
            if (event.key === "Enter") {
                event.preventDefault();
                runSearch();
            }
        });
    }
})();
