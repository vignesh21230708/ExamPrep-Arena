/* Admin dashboard delete confirmation and PYQ metadata toggle */

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".delete-question-form").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const confirmed = window.confirm("Delete this question permanently? This cannot be undone.");
      if (!confirmed) {
        event.preventDefault();
      }
    });
  });

  const categorySelect = document.getElementById("category");
  const pyqBox = document.getElementById("pyqMetadataBox");
  const sourceInput = document.getElementById("source");

  function syncPyqBox() {
    if (!categorySelect || !pyqBox) return;
    const isPyq = categorySelect.value === "pyq";
    pyqBox.classList.toggle("is-hidden", !isPyq);
    if (sourceInput && !sourceInput.dataset.userEdited) {
      if (categorySelect.value === "original") {
        sourceInput.value = "ExamPrep Arena Original Editorial Bank";
      } else if (categorySelect.value === "mock") {
        sourceInput.value = "ExamPrep Arena Mock Test Bank (Original)";
      } else if (categorySelect.value === "pyq" && sourceInput.value.includes("Original")) {
        sourceInput.value = "Independently Rewritten — SSC CHSL Tier-I Public Exam Archive";
      }
    }
  }

  if (sourceInput) {
    sourceInput.addEventListener("input", () => {
      sourceInput.dataset.userEdited = "1";
    });
  }

  if (categorySelect && pyqBox) {
    categorySelect.addEventListener("change", syncPyqBox);
    syncPyqBox();
  }
});
