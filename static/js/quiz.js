/* ==========================================================================
   Quiz runner: selection, timer, submit, review
   ========================================================================== */

(function () {
    "use strict";

    const config = window.SM_QUIZ;
    if (!config) return;

    const SM = window.SM;

    const form = document.getElementById("quizForm");
    const progressBar = document.getElementById("progressBar");
    const answerCount = document.getElementById("answerCount");
    const submitButton = document.getElementById("submitQuiz");
    const timerNode = document.getElementById("quizTimer");
    const resultModalEl = document.getElementById("resultModal");

    let resultModal = null;
    if (resultModalEl && window.bootstrap) {
        resultModal = window.bootstrap.Modal.getOrCreateInstance(resultModalEl);
    }

    const timeLimit = config.timeLimit || 0;

    // The server stamps the start of the attempt and enforces the limit, so
    // the countdown has to run from the very same starting point.  The
    // client clock is only used to measure the time that passes after the
    // page was loaded; ``serverNow`` is the server's clock at that moment.
    const loadedAt = Date.now();
    const serverElapsed =
        config.startTime && config.serverNow
            ? Math.max(0, (config.serverNow - config.startTime) / 1000)
            : 0;

    // The attempt started this long ago, in client milliseconds.
    const startedAt = loadedAt - serverElapsed * 1000;

    // Counting down to a deadline rather than by one second at a time keeps
    // the display honest even when the browser throttles the timer.
    const deadline = timeLimit ? startedAt + timeLimit * 1000 : null;
    let timerHandle = null;
    let submitted = false;

    /* ------------------------------------------------------------------
     * Option selection
     * ---------------------------------------------------------------- */
    function updateProgress() {
        const cards = document.querySelectorAll("[data-question-card]");
        let answered = 0;

        cards.forEach(function (card) {
            const checked = card.querySelector("input:checked");
            card.querySelectorAll(".quiz-option").forEach(function (option) {
                const radio = option.querySelector("input");
                option.classList.toggle("selected", !!radio.checked);
            });
            if (checked) answered += 1;
        });

        const total = cards.length || 1;
        if (progressBar) progressBar.style.width = (answered / total) * 100 + "%";
        if (answerCount) {
            answerCount.textContent = answered + " of " + total + " answered";
        }
        return answered;
    }

    form.addEventListener("change", function (event) {
        if (event.target.type === "radio") updateProgress();
    });
    updateProgress();

    /* ------------------------------------------------------------------
     * Timer
     * ---------------------------------------------------------------- */
    function formatTime(seconds) {
        const minutes = Math.floor(seconds / 60);
        const rest = seconds % 60;
        return minutes + ":" + String(rest).padStart(2, "0");
    }

    function remainingSeconds() {
        if (!deadline) return 0;
        return Math.max(0, Math.round((deadline - Date.now()) / 1000));
    }

    function paintTimer() {
        if (!timerNode) return 0;
        const left = remainingSeconds();
        timerNode.textContent = formatTime(left);
        timerNode.classList.toggle("warning", left <= 30);
        return left;
    }

    function startTimer() {
        if (!timeLimit || !timerNode) return;
        if (timerHandle) {
            clearInterval(timerHandle);
            timerHandle = null;
        }

        // Paint straight away, otherwise the raw number of seconds shows
        // until the first tick.
        if (paintTimer() <= 0) {
            SM.toast("Time is up — your answers were submitted.", "warning");
            submitQuiz(true);
            return;
        }

        timerHandle = setInterval(function () {
            if (remainingSeconds() <= 0) {
                clearInterval(timerHandle);
                timerHandle = null;
                SM.toast("Time is up — your answers were submitted.", "warning");
                submitQuiz(true);
                return;
            }
            paintTimer();
        }, 1000);
    }

    function clearTimer() {
        if (timerHandle) {
            clearInterval(timerHandle);
            timerHandle = null;
        }
    }

    if (typeof window.addEventListener === "function") {
        window.addEventListener("pagehide", clearTimer);
        window.addEventListener("beforeunload", clearTimer);
    }

    startTimer();

    /* ------------------------------------------------------------------
     * Submit
     * ---------------------------------------------------------------- */
    submitButton.addEventListener("click", function (event) {
        event.preventDefault();
        submitQuiz(false);
    });

    async function submitQuiz(auto) {
        if (submitted) return;
        submitted = true;

        clearTimer();
        submitButton.disabled = true;
        submitButton.innerHTML =
            '<span class="spinner-border spinner-border-sm me-2"></span>Scoring…';

        const answers = {};
        document.querySelectorAll("[data-question-card]").forEach(function (card) {
            const questionId = card.dataset.questionCard;
            const checked = card.querySelector("input:checked");
            if (checked) answers[questionId] = parseInt(checked.value, 10);
        });

        const elapsed = Math.round((Date.now() - startedAt) / 1000);

        try {
            const result = await SM.apiFetch(config.submitUrl, {
                method: "POST",
                body: {
                    answers: answers,
                    time_taken_seconds: elapsed
                }
            });
            showResult(result);
        } catch (error) {
            submitted = false;
            submitButton.disabled = false;
            submitButton.innerHTML =
                '<i class="bi bi-check2-circle me-1"></i> Submit answers';
            // The countdown was stopped for the submit, so it has to be put
            // back - otherwise the student is left with a frozen timer and
            // no way to see how much time is really left.
            if (remainingSeconds() > 0) startTimer();
            SM.toast(error.message, "danger");
        }
    }

    /* ------------------------------------------------------------------
     * Result rendering
     * ---------------------------------------------------------------- */
    let confettiFrame = null;
    let confettiCanvas = null;

    function cancelConfetti() {
        if (confettiFrame !== null) {
            cancelAnimationFrame(confettiFrame);
            confettiFrame = null;
        }
        if (confettiCanvas) {
            confettiCanvas.remove();
            confettiCanvas = null;
        }
    }

    if (typeof window.addEventListener === "function") {
        window.addEventListener("pagehide", cancelConfetti);
        window.addEventListener("beforeunload", cancelConfetti);
    }
    if (resultModalEl && typeof resultModalEl.addEventListener === "function") {
        resultModalEl.addEventListener("hidden.bs.modal", cancelConfetti);
    }

    function launchConfetti() {
        cancelConfetti();
        const canvas = document.createElement("canvas");
        confettiCanvas = canvas;
        canvas.style.position = "fixed";
        canvas.style.inset = "0";
        canvas.style.pointerEvents = "none";
        canvas.style.zIndex = "10000";
        canvas.width = window.innerWidth;
        canvas.height = window.innerHeight;
        document.body.appendChild(canvas);
        const ctx = canvas.getContext("2d");
        const pieces = [];
        const colors = ["#6366f1", "#14b8a6", "#f59e0b", "#ef4444", "#10b981"];
        for (let i = 0; i < 120; i++) {
            pieces.push({
                x: Math.random() * canvas.width,
                y: Math.random() * -canvas.height,
                w: 6 + Math.random() * 6,
                h: 8 + Math.random() * 8,
                color: colors[i % colors.length],
                vy: 2 + Math.random() * 3,
                vx: (Math.random() - 0.5) * 2,
                rot: Math.random() * Math.PI,
                vr: (Math.random() - 0.5) * 0.2
            });
        }
        let frames = 0;
        function draw() {
            if (!confettiCanvas) return;
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            pieces.forEach(function (p) {
                p.x += p.vx;
                p.y += p.vy;
                p.rot += p.vr;
                p.vy += 0.05;
                ctx.save();
                ctx.translate(p.x, p.y);
                ctx.rotate(p.rot);
                ctx.fillStyle = p.color;
                ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
                ctx.restore();
            });
            frames++;
            if (frames < 180) {
                confettiFrame = requestAnimationFrame(draw);
            } else {
                cancelConfetti();
            }
        }
        confettiFrame = requestAnimationFrame(draw);
    }
    function showResult(payload) {
        const attempt = payload.attempt;
        const results = payload.results || [];

        const passed = attempt.percentage >= 50;
        const title = document.getElementById("resultTitle");
        title.innerHTML = passed
            ? '<i class="bi bi-trophy text-warning me-2"></i>' +
              "You scored " + attempt.percentage.toFixed(0) + "%"
            : '<i class="bi bi-arrow-repeat text-danger me-2"></i>' +
              "You scored " + attempt.percentage.toFixed(0) + "%";

        let html =
            '<div class="row g-3 text-center mb-4">' +
            '<div class="col-4"><div class="fs-4 fw-bold">' + attempt.correct_count + "</div>" +
            '<div class="text-body-secondary small">correct</div></div>' +
            '<div class="col-4"><div class="fs-4 fw-bold">' + attempt.question_count + "</div>" +
            '<div class="text-body-secondary small">questions</div></div>' +
            '<div class="col-4"><div class="fs-4 fw-bold">' + Math.round(attempt.time_taken_seconds) + "s</div>" +
            '<div class="text-body-secondary small">time taken</div></div>' +
            "</div>";

        if (payload.incorrect_topics && payload.incorrect_topics.length) {
            html +=
                '<div class="alert alert-warning py-2 small"><i class="bi bi-bullseye me-1"></i>' +
                "Review these topics: <strong>" +
                SM.escapeHtml(payload.incorrect_topics.join(", ")) +
                "</strong>. You can generate a practice quiz for them from your dashboard.</div>";
        }

        html += '<h3 class="h6 fw-bold mt-4 mb-2">Review</h3>';

        results.forEach(function (item, index) {
            const state = item.is_correct ? "correct" : "incorrect";
            const icon = item.is_correct ? "check-circle" : "x-circle";
            const colour = item.is_correct ? "success" : "danger";

            html +=
                '<div class="border rounded p-3 mb-2" style="border-color:var(--sm-border) !important;">' +
                '<div class="fw-medium mb-2">Q' + (index + 1) + ". " + SM.escapeHtml(item.question) + "</div>";

            (item.options || []).forEach(function (option, optionIndex) {
                let classes = "quiz-option disabled";
                let mark = "";
                if (optionIndex === item.correct_index) {
                    classes += " correct";
                    mark = '<i class="bi bi-check-circle-fill text-success ms-auto"></i>';
                } else if (optionIndex === item.chosen_index) {
                    classes += " incorrect";
                    mark = '<i class="bi bi-x-circle-fill text-danger ms-auto"></i>';
                }
                html +=
                    '<div class="' + classes + '">' +
                    '<span class="flex-grow-1">' + SM.escapeHtml(option) + "</span>" +
                    mark +
                    "</div>";
            });

            html +=
                '<div class="small text-body-secondary mt-2"><i class="bi bi-' + icon +
                " text-" + colour + ' me-1"></i><strong>' +
                (item.is_correct ? "Correct" : "Your answer: " +
                    SM.escapeHtml(
                        item.options && item.chosen_index !== null && item.chosen_index !== undefined
                            ? item.options[item.chosen_index]
                            : "not answered"
                    )) +
                "</strong></div>";

            if (item.explanation) {
                html +=
                    '<div class="small mt-1 p-2 rounded" style="background:var(--sm-bg);">' +
                    SM.escapeHtml(item.explanation) + "</div>";
            }
            if (item.source_citation) {
                html +=
                    '<div class="small text-body-secondary mt-1"><i class="bi bi-file-earmark-text me-1"></i>' +
                    SM.escapeHtml(item.source_citation) + "</div>";
            }
            html += "</div>";
        });

        document.getElementById("resultBody").innerHTML = html;

        if (attempt.percentage >= 90) launchConfetti();
        if (resultModal) resultModal.show();
    }
})();
