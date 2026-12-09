/* Exam-Pattern Mock Test Runner (Timer, Palette, Section Tabs & Auto-Submit) */

document.addEventListener("DOMContentLoaded", () => {
  const examApp = document.getElementById("mockExamApp");
  if (!examApp) return;

  const totalDuration = Number(examApp.dataset.durationSeconds || 720);
  const saveUrl = examApp.dataset.saveUrl;
  const submitUrl = examApp.dataset.submitUrl;

  const timerEl = document.getElementById("examTimer");
  const submitBtn = document.getElementById("submitExamBtn");
  const sectionTabsEl = document.getElementById("examSectionTabs");
  const cardEl = document.getElementById("examQuestionCard");
  const paletteEl = document.getElementById("examPaletteGrid");
  const summaryEl = document.getElementById("examSummaryCounts");

  let questions = [];
  try {
    questions = JSON.parse(document.getElementById("mockSessionData").textContent || "[]");
  } catch {
    questions = [];
  }

  let currentIdx = 0;
  let remainingSeconds = totalDuration;
  let isSubmitting = false;

  const answers = {}; // questionId -> "A" | "B" | "C" | "D"
  const marked = new Set();
  const visited = new Set([0]);

  // Restore any saved draft state from server payload
  questions.forEach((q, idx) => {
    if (q.selected_option) answers[q.id] = q.selected_option;
    if (q.marked_for_review) marked.add(q.id);
    if (q.selected_option || q.marked_for_review) visited.add(idx);
  });

  const sectionsOrder = [];
  questions.forEach((q) => {
    if (!sectionsOrder.includes(q.section)) sectionsOrder.push(q.section);
  });

  function formatTime(secs) {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  async function persistDraft(questionId) {
    try {
      await fetchJSON(saveUrl, {
        method: "POST",
        body: JSON.stringify({
          question_id: questionId,
          selected_option: answers[questionId] || null,
          marked_for_review: marked.has(questionId),
        }),
      });
    } catch {
      // Draft sync failure shouldn't interrupt active exam flow
    }
  }

  function renderSectionTabs() {
    const activeSection = questions[currentIdx]?.section;
    sectionTabsEl.innerHTML = sectionsOrder
      .map((sec) => {
        const cls = sec === activeSection ? "section-tab active" : "section-tab";
        return `<button type="button" class="${cls}" data-section="${escapeHTML(sec)}">${escapeHTML(sec)}</button>`;
      })
      .join("");

    sectionTabsEl.querySelectorAll(".section-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetIdx = questions.findIndex((q) => q.section === btn.dataset.section);
        if (targetIdx !== -1) {
          goToQuestion(targetIdx);
        }
      });
    });
  }

  function renderPalette() {
    let answeredCount = 0;
    let markedCount = 0;

    paletteEl.innerHTML = questions
      .map((q, idx) => {
        const hasAns = Boolean(answers[q.id]);
        const isMarked = marked.has(q.id);
        if (hasAns) answeredCount += 1;
        if (isMarked) markedCount += 1;

        let cls = "pal-btn";
        if (isMarked) cls += " review";
        else if (hasAns) cls += " answered";
        else if (visited.has(idx)) cls += " visited";
        if (idx === currentIdx) cls += " current";

        return `<button type="button" class="${cls}" data-idx="${idx}">${idx + 1}</button>`;
      })
      .join("");

    const unattempted = questions.length - answeredCount;
    summaryEl.innerHTML = `
      <strong>Answered:</strong> ${answeredCount} &bull;
      <strong>Marked:</strong> ${markedCount} &bull;
      <strong>Unattempted:</strong> ${unattempted}
    `;

    paletteEl.querySelectorAll(".pal-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        goToQuestion(Number(btn.dataset.idx));
      });
    });
  }

  function goToQuestion(idx) {
    currentIdx = idx;
    visited.add(idx);
    renderExam();
  }

  function renderExam() {
    if (!questions.length) {
      cardEl.innerHTML = `<p class="text-danger">No questions found in this mock session.</p>`;
      return;
    }

    renderSectionTabs();
    renderPalette();

    const q = questions[currentIdx];
    const currentChoice = answers[q.id] || null;
    const isMarked = marked.has(q.id);

    const optionsHtml = ["A", "B", "C", "D"]
      .map((key) => {
        const cls = currentChoice === key ? "option-btn selected" : "option-btn";
        return `
          <button type="button" class="${cls}" data-opt="${key}">
            <span class="opt-letter">${key}</span>
            <span>${escapeHTML(q.options[key])}</span>
          </button>
        `;
      })
      .join("");

    cardEl.innerHTML = `
      <div class="question-meta">
        <span class="feature-badge badge-mock">Question ${currentIdx + 1} of ${questions.length}</span>
        <span class="pill">${escapeHTML(q.section)}</span>
        <span class="pill">${escapeHTML(q.topic)}</span>
        ${isMarked ? `<span class="feature-badge badge-pyq">Marked for Review</span>` : ""}
      </div>
      <p class="question-stem">${escapeHTML(q.question_text)}</p>
      <div class="options-list">${optionsHtml}</div>
      <div class="question-actions">
        <div class="action-group">
          <button type="button" class="btn btn-outline" id="mockPrevBtn" ${currentIdx === 0 ? "disabled" : ""}>&larr; Previous</button>
          <button type="button" class="btn btn-outline" id="mockClearBtn" ${!currentChoice ? "disabled" : ""}>Clear Response</button>
        </div>
        <div class="action-group">
          <button type="button" class="btn btn-outline" id="mockReviewBtn">
            ${isMarked ? "Unmark Review" : "Mark for Review"} &amp; Next
          </button>
          <button type="button" class="btn btn-primary" id="mockNextBtn">
            ${currentIdx >= questions.length - 1 ? "Save Answer" : "Save & Next &rarr;"}
          </button>
        </div>
      </div>
    `;

    cardEl.querySelectorAll(".option-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        answers[q.id] = btn.dataset.opt;
        persistDraft(q.id);
        renderExam();
      });
    });

    const prevBtn = document.getElementById("mockPrevBtn");
    const clearBtn = document.getElementById("mockClearBtn");
    const reviewBtn = document.getElementById("mockReviewBtn");
    const nextBtn = document.getElementById("mockNextBtn");

    if (prevBtn) {
      prevBtn.addEventListener("click", () => {
        if (currentIdx > 0) goToQuestion(currentIdx - 1);
      });
    }

    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        delete answers[q.id];
        persistDraft(q.id);
        renderExam();
      });
    }

    if (reviewBtn) {
      reviewBtn.addEventListener("click", () => {
        if (marked.has(q.id)) marked.delete(q.id);
        else marked.add(q.id);
        persistDraft(q.id);
        if (currentIdx < questions.length - 1) goToQuestion(currentIdx + 1);
        else renderExam();
      });
    }

    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        persistDraft(q.id);
        if (currentIdx < questions.length - 1) goToQuestion(currentIdx + 1);
        else renderExam();
      });
    }
  }

  async function submitExam(autoSubmit = false) {
    if (isSubmitting) return;
    if (!autoSubmit) {
      const answeredCount = Object.keys(answers).length;
      const unattempted = questions.length - answeredCount;
      const ok = window.confirm(
        `Submit Mock Test?\n\nAnswered: ${answeredCount}\nUnattempted: ${unattempted}\nMarked for Review: ${marked.size}`
      );
      if (!ok) return;
    }

    isSubmitting = true;
    submitBtn.disabled = true;
    submitBtn.textContent = "Submitting...";

    const timeTaken = Math.max(0, totalDuration - remainingSeconds);
    try {
      const res = await fetchJSON(submitUrl, {
        method: "POST",
        body: JSON.stringify({
          answers,
          marked_ids: Array.from(marked),
          time_taken_seconds: timeTaken,
        }),
      });
      window.location.href = res.redirect_url;
    } catch (err) {
      isSubmitting = false;
      submitBtn.disabled = false;
      submitBtn.textContent = "Submit Test";
      alert(err.message || "Error submitting mock test.");
    }
  }

  submitBtn.addEventListener("click", () => submitExam(false));

  const timerInterval = setInterval(() => {
    remainingSeconds -= 1;
    if (remainingSeconds <= 0) {
      remainingSeconds = 0;
      timerEl.textContent = "00:00";
      clearInterval(timerInterval);
      submitExam(true);
      return;
    }
    timerEl.textContent = formatTime(remainingSeconds);
    if (remainingSeconds <= 300) {
      timerEl.classList.add("timer-warning");
    }
  }, 1000);

  renderExam();
});
