/* ==========================================================================
   Generated artefacts and saved notes: preview and save to notes
   ========================================================================== */

(function () {
    "use strict";

    const config = window.SM_ARTIFACTS;
    if (!config) return;

    const SM = window.SM;

    /** Open a modal with a title, a body of Markdown and an optional action.
     *
     * The body is inserted as HTML, so it is rendered through the Markdown
     * helper, which escapes the text first.
     */
    function openPreview(title, bodyHtml, actionHtml) {
        const modal = document.createElement("div");
        modal.className = "modal fade";
        modal.innerHTML =
            '<div class="modal-dialog modal-lg modal-dialog-scrollable"><div class="modal-content">' +
            '<div class="modal-header"><h2 class="modal-title fs-5"></h2>' +
            '<button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button></div>' +
            '<div class="modal-body"><div class="artifact-body"></div></div>' +
            '<div class="modal-footer"></div></div></div>';
        document.body.appendChild(modal);

        modal.querySelector(".modal-title").textContent = title;
        modal.querySelector(".artifact-body").innerHTML = bodyHtml;

        const footer = modal.querySelector(".modal-footer");
        if (actionHtml) {
            footer.innerHTML = actionHtml;
        }
        footer.insertAdjacentHTML(
            "beforeend",
            '<button type="button" class="btn btn-primary" data-bs-dismiss="modal">Close</button>'
        );

        const instance = new window.bootstrap.Modal(modal);
        instance.show();

        modal.addEventListener("hidden.bs.modal", function () {
            modal.remove();
        });
    }

    document.addEventListener("click", async function (event) {
        const button = event.target.closest("[data-view-artifact]");
        if (!button) return;

        const id = button.dataset.viewArtifact;
        button.disabled = true;

        try {
            const result = await SM.apiFetch(config.listUrl + id + "/", { method: "GET" });
            const body = result.text || "";
            const preview =
                body.length > 20000 ? body.slice(0, 20000) + "\n\n… (truncated)" : body;

            openPreview(
                result.title,
                SM.renderMarkdown(preview),
                '<button class="btn btn-outline-primary" data-save-artifact="' +
                    SM.escapeHtml(id) +
                    '"><i class="bi bi-bookmark me-1"></i>Save to notes</button>'
            );
        } catch (error) {
            SM.toast(error.message, "danger");
        } finally {
            button.disabled = false;
        }
    });

    document.addEventListener("click", async function (event) {
        const button = event.target.closest("[data-view-note]");
        if (!button) return;

        const id = button.dataset.viewNote;
        button.disabled = true;

        try {
            const note = await SM.apiFetch(config.noteUrl + id + "/", { method: "GET" });
            openPreview(note.title || "Saved note", SM.renderMarkdown(note.body || ""));
        } catch (error) {
            SM.toast(error.message, "danger");
        } finally {
            button.disabled = false;
        }
    });

    document.addEventListener("click", async function (event) {
        const button = event.target.closest("[data-save-artifact]");
        if (!button) return;

        const id = button.dataset.saveArtifact;
        button.disabled = true;

        try {
            await SM.apiFetch(config.saveNoteUrl, {
                method: "POST",
                body: { artifact: id }
            });
            SM.toast("Saved to your notes.", "success");
            button.innerHTML = '<i class="bi bi-bookmark-check me-1"></i>Saved';
        } catch (error) {
            button.disabled = false;
            SM.toast(error.message, "danger");
        }
    });
})();
