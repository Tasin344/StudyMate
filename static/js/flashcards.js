/* ==========================================================================
   Flashcard review: flip, grade, spaced-repetition scheduling
   ========================================================================== */

(function () {
    "use strict";

    const config = window.SM_FLASHCARDS;
    if (!config || !config.cards || !config.cards.length) return;

    const SM = window.SM;

    const card = document.getElementById("flashcard");
    const frontNode = document.getElementById("cardFront");
    const backNode = document.getElementById("cardBack");
    const counter = document.getElementById("cardCounter");
    const hint = document.getElementById("reviewHint");

    const btnMissed = document.getElementById("btnMissed");
    const btnFlip = document.getElementById("btnFlip");
    const btnGotIt = document.getElementById("btnGotIt");

    // The queue holds cards still to be seen this session.  Missed cards are
    // pushed back onto the end of the queue.  The card being shown is always
    // the first one: grading removes it, so the next card slides forward.
    let queue = config.cards.slice();
    let reviewed = 0;
    let correct = 0;
    let flipped = false;

    function render() {
        if (!queue.length) {
            card.style.display = "none";
            btnMissed.disabled = true;
            btnFlip.disabled = true;
            btnGotIt.disabled = true;
            const rate = reviewed ? Math.round((correct / reviewed) * 100) : 0;
            counter.textContent = "Done";
            hint.innerHTML =
                "<strong>Session complete.</strong> " +
                reviewed +
                " card(s) reviewed, " +
                rate +
                "% correct.";
            return;
        }

        const current = queue[0];
        frontNode.textContent = current.front;
        backNode.textContent = current.back;
        // The card being shown, and the number of cards this session still
        // has to get through.  A missed card comes back, so the total grows.
        counter.textContent = reviewed + 1 + " / " + (reviewed + queue.length);
        flipped = false;
        card.classList.remove("flipped");
    }

    function flip() {
        flipped = !flipped;
        card.classList.toggle("flipped", flipped);
    }

    async function grade(wasCorrect) {
        const current = queue[0];
        if (!current) return;

        const quality = wasCorrect ? 4 : 1;

        try {
            await SM.apiFetch(config.reviewUrl, {
                method: "POST",
                body: { card: current.id, quality: quality, was_correct: wasCorrect }
            });
        } catch (error) {
            SM.toast(error.message, "danger");
        }

        reviewed += 1;
        if (wasCorrect) {
            correct += 1;
            // A correct card leaves the session queue.
            queue.shift();
        } else {
            // A missed card goes to the back of the queue for another look.
            queue.push(queue.shift());
        }

        render();
    }

    card.addEventListener("click", flip);
    card.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            flip();
        }
    });

    btnFlip.addEventListener("click", flip);
    btnMissed.addEventListener("click", function () {
        grade(false);
    });
    btnGotIt.addEventListener("click", function () {
        grade(true);
    });

    document.addEventListener("keydown", function (event) {
        const tag = event.target.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

        if (event.key === " ") {
            // The space bar must not be hijacked when it belongs to the
            // focused control: a button uses it to press itself, and the
            // card has its own handler.  Flipping here as well would undo
            // the flip or swallow the button press.
            if (tag === "BUTTON" || tag === "A" || card.contains(event.target)) return;
            event.preventDefault();
            flip();
        } else if (event.key === "1") {
            grade(false);
        } else if (event.key === "2") {
            grade(true);
        }
    });

    render();
})();
