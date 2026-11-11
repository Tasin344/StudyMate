/* ==========================================================================
   Standalone upload page
   ========================================================================== */

(function () {
    "use strict";

    const config = window.SM_UPLOAD;
    if (!config) return;

    const SM = window.SM;

    const dropZone = document.getElementById("dropZone");
    const fileInput = document.getElementById("fileInput");
    const result = document.getElementById("uploadResult");
    const courseSelect = document.getElementById("course");

    if (!dropZone || !fileInput) return;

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
        if (files && files.length) upload(files[0]);
    });

    fileInput.addEventListener("change", function () {
        if (fileInput.files && fileInput.files.length) upload(fileInput.files[0]);
        fileInput.value = "";
    });

    async function upload(file) {
        const formData = new FormData();
        formData.append("course", courseSelect.value);
        formData.append("file", file);

        result.innerHTML =
            '<div class="d-flex align-items-center gap-2 py-2">' +
            '<div class="flex-grow-1"><div class="fw-medium small text-truncate"></div>' +
            '<div class="text-body-secondary small">Uploading…</div></div>' +
            '<div class="spinner-border spinner-border-sm text-primary"></div></div>';
        result.querySelector(".fw-medium").textContent = file.name;

        try {
            const uploaded = await SM.apiFetch(config.uploadUrl, {
                method: "POST",
                body: formData
            });
            result.innerHTML =
                '<div class="alert alert-success py-2 small mb-0">' +
                '<i class="bi bi-check-circle me-1"></i>Uploaded <strong>' +
                SM.escapeHtml(uploaded.title) +
                "</strong>. It is being extracted and indexed now. " +
                '<a href="' + config.listUrl + '">View all documents</a></div>';
            SM.toast("Upload accepted.", "success");
        } catch (error) {
            result.innerHTML =
                '<div class="alert alert-danger py-2 small mb-0">' +
                SM.escapeHtml(error.message) + "</div>";
            SM.toast(error.message, "danger");
        }
    }
})();
