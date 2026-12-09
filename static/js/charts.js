/* Lightweight Vanilla JS Canvas Charts & Progress Controls */

document.addEventListener("DOMContentLoaded", () => {
  const dataScript = document.getElementById("progressSummaryData");
  let summary = null;
  if (dataScript) {
    try {
      summary = JSON.parse(dataScript.textContent || "{}");
    } catch {
      summary = null;
    }
  }

  function setupCanvas(canvas) {
    const dpr = window.devicePixelRatio || 1;
    const width = canvas.parentElement.clientWidth || 480;
    const height = Number(canvas.getAttribute("height") || 240);
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);
    return { ctx, width, height };
  }

  function drawEmptyState(ctx, width, height, message) {
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = "#64748b";
    ctx.font = "14px Inter, Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(message, width / 2, height / 2);
  }

  function drawSectionBarChart() {
    const canvas = document.getElementById("sectionAccuracyChart");
    if (!canvas || !summary) return;
    const { ctx, width, height } = setupCanvas(canvas);
    const stats = summary.section_stats || [];
    const hasData = stats.some((s) => s.attempts > 0);

    if (!hasData) {
      drawEmptyState(ctx, width, height, "Solve questions to view section accuracy");
      return;
    }

    const pad = { top: 20, right: 20, bottom: 48, left: 42 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;

    ctx.clearRect(0, 0, width, height);

    // Horizontal grid lines (0%, 25%, 50%, 75%, 100%)
    ctx.strokeStyle = "#e2e8f0";
    ctx.fillStyle = "#64748b";
    ctx.font = "11px Inter, Segoe UI, sans-serif";
    ctx.textAlign = "right";
    [0, 25, 50, 75, 100].forEach((val) => {
      const y = pad.top + plotH - (val / 100) * plotH;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(width - pad.right, y);
      ctx.stroke();
      ctx.fillText(`${val}%`, pad.left - 6, y + 4);
    });

    const shortLabels = {
      "General Intelligence": "Reasoning",
      "General Awareness": "Awareness",
      "Quantitative Aptitude": "Quant",
      "English Language": "English",
    };

    const colors = ["#1d4ed8", "#0f766e", "#7c3aed", "#b45309"];
    const barSlot = plotW / stats.length;
    const barW = Math.min(54, barSlot * 0.56);

    stats.forEach((item, idx) => {
      const x = pad.left + idx * barSlot + (barSlot - barW) / 2;
      const barH = (item.accuracy / 100) * plotH;
      const y = pad.top + plotH - barH;

      ctx.fillStyle = colors[idx % colors.length];
      ctx.beginPath();
      ctx.roundRect(x, y, barW, Math.max(2, barH), [6, 6, 0, 0]);
      ctx.fill();

      // Value label
      ctx.fillStyle = "#0f172a";
      ctx.font = "bold 12px Inter, Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(`${item.accuracy}%`, x + barW / 2, Math.max(pad.top + 12, y - 6));

      // Section label
      ctx.fillStyle = "#475569";
      ctx.font = "12px Inter, Segoe UI, sans-serif";
      ctx.fillText(shortLabels[item.section] || item.section, x + barW / 2, height - 18);
    });
  }

  function drawMockTrendChart() {
    const canvas = document.getElementById("mockTrendChart");
    if (!canvas || !summary) return;
    const { ctx, width, height } = setupCanvas(canvas);
    const mocks = summary.mock_trend || [];

    if (!mocks.length) {
      drawEmptyState(ctx, width, height, "Complete a mock test to plot your score trend");
      return;
    }

    const pad = { top: 22, right: 24, bottom: 42, left: 42 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;

    ctx.clearRect(0, 0, width, height);

    ctx.strokeStyle = "#e2e8f0";
    ctx.fillStyle = "#64748b";
    ctx.font = "11px Inter, Segoe UI, sans-serif";
    ctx.textAlign = "right";
    [0, 25, 50, 75, 100].forEach((val) => {
      const y = pad.top + plotH - (val / 100) * plotH;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(width - pad.right, y);
      ctx.stroke();
      ctx.fillText(`${val}%`, pad.left - 6, y + 4);
    });

    const points = mocks.map((m, idx) => {
      const pct = m.max_marks > 0 ? Math.max(0, Math.round((m.score / m.max_marks) * 1000) / 10) : 0;
      const x =
        mocks.length === 1
          ? pad.left + plotW / 2
          : pad.left + (idx / (mocks.length - 1)) * plotW;
      const y = pad.top + plotH - (Math.min(100, pct) / 100) * plotH;
      return { x, y, pct, label: `M${idx + 1}` };
    });

    if (points.length > 1) {
      ctx.strokeStyle = "#1d4ed8";
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      points.forEach((pt, idx) => {
        if (idx === 0) ctx.moveTo(pt.x, pt.y);
        else ctx.lineTo(pt.x, pt.y);
      });
      ctx.stroke();
    }

    points.forEach((pt) => {
      ctx.fillStyle = "#1d4ed8";
      ctx.beginPath();
      ctx.arc(pt.x, pt.y, 5, 0, Math.PI * 2);
      ctx.fill();

      ctx.fillStyle = "#0f172a";
      ctx.font = "bold 11px Inter, Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(`${pt.pct}%`, pt.x, Math.max(pad.top + 12, pt.y - 10));

      ctx.fillStyle = "#475569";
      ctx.font = "11px Inter, Segoe UI, sans-serif";
      ctx.fillText(pt.label, pt.x, height - 14);
    });
  }

  function renderAllCharts() {
    drawSectionBarChart();
    drawMockTrendChart();
  }

  document.querySelectorAll(".progress-fill[data-width]").forEach((bar) => {
    const val = Math.max(0, Math.min(100, Number(bar.dataset.width || 0)));
    bar.style.width = `${val}%`;
  });

  renderAllCharts();
  window.addEventListener("resize", renderAllCharts);

  const resetBtn = document.getElementById("resetProgressBtn");
  if (resetBtn) {
    resetBtn.addEventListener("click", async () => {
      const confirmed = window.confirm(
        "Reset all recorded practice attempts, PYQ attempts, and mock test history? Your question banks will remain intact."
      );
      if (!confirmed) return;

      resetBtn.disabled = true;
      try {
        await fetchJSON(resetBtn.dataset.resetUrl, {
          method: "POST",
          body: JSON.stringify({ confirm: true }),
        });
        window.location.reload();
      } catch (err) {
        resetBtn.disabled = false;
        alert(err.message || "Failed to reset progress.");
      }
    });
  }
});
