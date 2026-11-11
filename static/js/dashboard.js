/* ==========================================================================
   Dashboard: activity chart and weak-topic practice
   ========================================================================== */

(function () {
    "use strict";

    const config = window.SM_DASHBOARD;
    if (!config) return;

    const SM = window.SM;

    function readJson(id) {
        const node = document.getElementById(id);
        if (!node) return null;
        try {
            return JSON.parse(node.textContent);
        } catch (error) {
            return null;
        }
    }

    /* ------------------------------------------------------------------
     * Activity chart (inline SVG, no chart library needed)
     * ---------------------------------------------------------------- */
    function drawActivityChart(svg, series) {
        if (!svg) return;
        if (!series || !series.length) {
            svg.innerHTML =
                '<text x="50%" y="50%" text-anchor="middle" class="chart-axis">' +
                "No activity recorded yet</text>";
            return;
        }

        const width = 700;
        const height = 190;
        const padding = { top: 12, right: 8, bottom: 24, left: 30 };
        const plotWidth = width - padding.left - padding.right;
        const plotHeight = height - padding.top - padding.bottom;

        const max = Math.max(1, ...series.map(function (item) { return item.count; }));
        const step = plotWidth / series.length;
        const barWidth = Math.max(3, Math.min(18, step * 0.62));

        const parts = [];

        // Horizontal grid lines and the y-axis labels.
        const gridLines = 4;
        for (let i = 0; i <= gridLines; i++) {
            const y = padding.top + (plotHeight / gridLines) * i;
            const value = Math.round(max - (max / gridLines) * i);
            parts.push(
                '<line x1="' + padding.left + '" y1="' + y + '" x2="' + (width - padding.right) +
                '" y2="' + y + '" class="chart-grid"/>'
            );
            parts.push(
                '<text x="' + (padding.left - 6) + '" y="' + (y + 3) +
                '" text-anchor="end" class="chart-axis">' + value + "</text>"
            );
        }

        // Bars.
        series.forEach(function (item, index) {
            const barHeight = (item.count / max) * plotHeight;
            const x = padding.left + step * index + (step - barWidth) / 2;
            const y = padding.top + plotHeight - barHeight;

            if (item.count > 0) {
                parts.push(
                    '<rect class="activity-bar" x="' + x + '" y="' + y + '" width="' + barWidth +
                    '" height="' + Math.max(2, barHeight) + '" rx="3">' +
                    '<title>' + SM.escapeHtml(item.date) + ": " + item.count + " action(s)</title></rect>"
                );
            }
        });

        // Date labels: first, middle and last.
        const labelIndexes = [0, Math.floor(series.length / 2), series.length - 1];
        labelIndexes.forEach(function (index, position) {
            const item = series[index];
            if (!item) return;
            const x = padding.left + step * index + step / 2;
            const anchor = position === 0 ? "start" : position === 2 ? "end" : "middle";
            parts.push(
                '<text x="' + x + '" y="' + (height - 6) + '" text-anchor="' + anchor +
                '" class="chart-axis">' + SM.escapeHtml(String(item.date).slice(5)) + "</text>"
            );
        });

        svg.setAttribute("viewBox", "0 0 " + width + " " + height);
        svg.setAttribute("preserveAspectRatio", "none");
        svg.innerHTML = parts.join("");

        const total = series.reduce(function (sum, item) { return sum + item.count; }, 0);
        const summary = document.getElementById("activitySummary");
        if (summary) {
            summary.textContent =
                total + " action(s) over the last " + series.length + " days, " +
                "peak of " + max + " in a day.";
        }
    }

    const chart = document.getElementById("activityChart");
    const initial = readJson("activityData");
    if (initial) drawActivityChart(chart, initial);

    /* ------------------------------------------------------------------
     * Practice weak topics
     * ---------------------------------------------------------------- */
    const practiceButton = document.getElementById("practiceWeakBtn");
    if (practiceButton) {
        practiceButton.addEventListener("click", async function () {
            const courseId = practiceButton.dataset.courseId;
            if (!courseId) {
                SM.toast("Open a course first, then practise its weak topics.", "warning");
                return;
            }

            const original = practiceButton.innerHTML;
            practiceButton.disabled = true;
            practiceButton.innerHTML =
                '<span class="spinner-border spinner-border-sm me-1"></span>Building…';

            try {
                const quiz = await SM.apiFetch(config.practiceUrl, {
                    method: "POST",
                    body: { course: courseId, count: 8 }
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
     * Course selector for practising weak topics
     * ---------------------------------------------------------------- */
    const weakCard = document.querySelector(".card-header .bi-bullseye");
    if (weakCard && config.courses && config.courses.length) {
        const header = weakCard.closest(".card-header");
        let select = header.querySelector("#weakCourseSelect");
        if (!select) {
            select = document.createElement("select");
            select.id = "weakCourseSelect";
            select.className = "form-select form-select-sm";
            select.style.width = "auto";
            select.innerHTML =
                '<option value="">Choose course…</option>' +
                config.courses
                    .map(function (course) {
                        return (
                            '<option value="' + SM.escapeHtml(course.id) + '">' +
                            SM.escapeHtml(course.code) +
                            "</option>"
                        );
                    })
                    .join("");
            header.appendChild(select);
        }

        select.addEventListener("change", function () {
            if (practiceButton) practiceButton.dataset.courseId = select.value;
        });
    }
})();
