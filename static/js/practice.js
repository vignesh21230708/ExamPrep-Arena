/* Interactive Practice & SSC CHSL PYQ Runner */

document.addEventListener("DOMContentLoaded", () => {
  const quizApp = document.getElementById("quizApp");
  if (!quizApp) return;

  const mode = quizApp.dataset.mode; // "original" or "pyq"
  const fetchUrl = quizApp.dataset.fetchUrl;
  const checkUrl = quizApp.dataset.checkUrl;

  const filterForm = document.getElementById("quizFilterForm");
  const sectionSelect = document.getElementById("filterSection");
  const topicSelect = document.getElementById("filterTopic");
  const quizCounter = document.getElementById("quizCounter");
  const sessionScoreEl = document.getElementById("quizSessionScore");
  const paletteEl = document.getElementById("quizPalette");
  const cardEl = document.getElementById("quizCard");

  let topicsBySection = {};
  const topicsScript = document.getElementById("topicsBySectionData");
  if (topicsScript) {
    try {
      topicsBySection = JSON.parse(topicsScript.textContent || "{}");
    } catch {
      topicsBySection = {};
    }
  }

  let questions = [];
  let currentIndex = 0;
  let attempts = {}; // questionId -> { selected, isCorrect, correctOption, explanation }
  let questionStartTime = Date.now();

  function syncTopicsDropdown() {
    if (!sectionSelect || !topicSelect) return;
    const selectedSection = sectionSelect.value;
    const currentTopic = topicSelect.value;

    let available = [];
    if (selectedSection && topicsBySection[selectedSection]) {
      available = topicsBySection[selectedSection];
    } else {
      const merged = new Set();
      Object.values(topicsBySection).forEach((list) => list.forEach((t) => merged.add(t)));
      available = Array.from(merged).sort();
    }

    topicSelect.innerHTML = '<option value="">All Topics</option>';
    available.forEach((t) => {
      const opt = document.createElement("option");
      opt.value = t;
      opt.textContent = t;
      if (t === currentTopic) opt.selected = true;
      topicSelect.appendChild(opt);
    });
  }

  function updateScorePill() {
    const entries = Object.values(attempts);
    const total = entries.length;
    const correct = entries.filter((a) => a.isCorrect).length;
    sessionScoreEl.textContent = `Session: ${correct} / ${total}`;
  }

  function renderPalette() {
    if (!questions.length) {
      paletteEl.innerHTML = "";
      return;
    }
    paletteEl.innerHTML = questions
      .map((q, idx) => {
        const res = attempts[q.id];
        let cls = "strip-btn";
        if (idx === currentIndex) cls += " active";
        if (res) cls += res.isCorrect ? " done-correct" : " done-wrong";
        return `<button type="button" class="${cls}" data-idx="${idx}">${idx + 1}</button>`;
      })
      .join("");

    paletteEl.querySelectorAll(".strip-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        currentIndex = Number(btn.dataset.idx);
        questionStartTime = Date.now();
        renderQuestion();
      });
    });
  }

  function renderQuestion() {
    updateScorePill();
    renderPalette();

    if (!questions.length) {
      quizCounter.textContent = "0 questions matched your filters";
      cardEl.innerHTML = `
        <div class="empty-state">
          <p>No questions found for the selected filters. Try broadening your selection.</p>
        </div>
      `;
      return;
    }

    const q = questions[currentIndex];
    const attempt = attempts[q.id];
    quizCounter.textContent = `Question ${currentIndex + 1} of ${questions.length}`;

    const pyqStatusLabel = q.is_verified_pyq
      ? "Verified Actual PYQ"
      : "Rewritten Practice Question (PYQ Pattern)";

    const categoryBadge =
      mode === "pyq"
        ? `<span class="feature-badge badge-pyq">SSC CHSL ${escapeHTML(q.exam_year)} &bull; ${escapeHTML(q.exam_tier)} &bull; ${escapeHTML(pyqStatusLabel)}</span>`
        : `<span class="feature-badge badge-original">Original Practice &bull; ${escapeHTML(q.difficulty)}</span>`;

    const provenanceNote =
      mode === "pyq"
        ? `<p class="muted provenance-note">Shift/Archive: ${escapeHTML(q.exam_shift)} &bull; Source: ${escapeHTML(q.source)}</p>`
        : "";

    const optionsHtml = ["A", "B", "C", "D"]
      .map((key) => {
        let cls = "option-btn";
        if (attempt) {
          if (key === attempt.correctOption) cls += " correct";
          else if (key === attempt.selected && !attempt.isCorrect) cls += " wrong";
        }
        return `
          <button type="button" class="${cls}" data-opt="${key}" ${attempt ? "disabled" : ""}>
            <span class="opt-letter">${key}</span>
            <span>${escapeHTML(q.options[key])}</span>
          </button>
        `;
      })
      .join("");

    const feedbackHtml = attempt
      ? `
        <div class="feedback-box ${attempt.isCorrect ? "feedback-correct" : "feedback-wrong"}">
          <strong>${attempt.isCorrect ? "Correct!" : `Incorrect — Correct Answer: ${escapeHTML(attempt.correctOption)}`}</strong>
          <p class="feedback-explanation">${escapeHTML(attempt.explanation)}</p>
        </div>
      `
      : "";

    cardEl.innerHTML = `
      <div class="question-meta">
        ${categoryBadge}
        <span class="pill">${escapeHTML(q.section)}</span>
        <span class="pill">${escapeHTML(q.topic)}</span>
      </div>
      ${provenanceNote}
      <p class="question-stem">${escapeHTML(q.question_text)}</p>
      <div class="options-list" id="optionsList">${optionsHtml}</div>
      <div class="question-actions">
        <div class="action-group">
          <button type="button" class="btn btn-outline" id="prevQBtn" ${currentIndex === 0 ? "disabled" : ""}>&larr; Previous</button>
          <button type="button" class="btn btn-primary" id="nextQBtn" ${currentIndex >= questions.length - 1 ? "disabled" : ""}>Next &rarr;</button>
        </div>
        ${!attempt ? `<button type="button" class="btn btn-secondary" id="checkBtn" disabled>Check Answer</button>` : ""}
      </div>
      ${feedbackHtml}
    `;

    let pendingChoice = null;
    const checkBtn = document.getElementById("checkBtn");

    if (!attempt) {
      cardEl.querySelectorAll(".option-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          cardEl.querySelectorAll(".option-btn").forEach((b) => b.classList.remove("selected"));
          btn.classList.add("selected");
          pendingChoice = btn.dataset.opt;
          if (checkBtn) checkBtn.disabled = false;
        });
      });

      if (checkBtn) {
        checkBtn.addEventListener("click", async () => {
          if (!pendingChoice) return;
          checkBtn.disabled = true;
          checkBtn.textContent = "Checking...";
          const elapsed = Math.max(1, Math.round((Date.now() - questionStartTime) / 1000));
          try {
            const res = await fetchJSON(checkUrl, {
              method: "POST",
              body: JSON.stringify({
                question_id: q.id,
                selected_option: pendingChoice,
                time_spent_seconds: elapsed,
              }),
            });
            attempts[q.id] = {
              selected: res.selected_option,
              isCorrect: res.is_correct,
              correctOption: res.correct_option,
              explanation: res.explanation,
            };
            renderQuestion();
          } catch (err) {
            checkBtn.disabled = false;
            checkBtn.textContent = "Check Answer";
            alert(err.message || "Could not verify answer.");
          }
        });
      }
    }

    const prevBtn = document.getElementById("prevQBtn");
    const nextBtn = document.getElementById("nextQBtn");
    if (prevBtn) {
      prevBtn.addEventListener("click", () => {
        if (currentIndex > 0) {
          currentIndex -= 1;
          questionStartTime = Date.now();
          renderQuestion();
        }
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        if (currentIndex < questions.length - 1) {
          currentIndex += 1;
          questionStartTime = Date.now();
          renderQuestion();
        }
      });
    }
  }

  async function loadQuestions() {
    const formData = new FormData(filterForm);
    const params = new URLSearchParams();
    for (const [k, v] of formData.entries()) {
      if (v) params.append(k, v);
    }

    cardEl.innerHTML = `<p class="muted">Loading questions...</p>`;
    try {
      const data = await fetchJSON(`${fetchUrl}?${params.toString()}`);
      questions = data.questions || [];
      currentIndex = 0;
      questionStartTime = Date.now();
      renderQuestion();
    } catch (err) {
      cardEl.innerHTML = `<p class="text-danger">${escapeHTML(err.message)}</p>`;
    }
  }

  if (sectionSelect) {
    sectionSelect.addEventListener("change", syncTopicsDropdown);
  }
  if (filterForm) {
    filterForm.addEventListener("submit", (e) => {
      e.preventDefault();
      loadQuestions();
    });
  }

  syncTopicsDropdown();
  loadQuestions();
});
