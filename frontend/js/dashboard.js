/**
 * AutoFlow AI — Dashboard overview powered strictly by live /api/history data.
 */
(function () {
  "use strict";

  const MODULES = [
    { key: "ai", label: "AI Processing", color: "#2563eb" },
    { key: "pdf", label: "PDF", color: "#0284c7" },
    { key: "excel", label: "Excel", color: "#059669" },
    { key: "files", label: "File Organizer", color: "#7c3aed" },
    { key: "email", label: "Email Drafts", color: "#d97706" },
  ];

  let moduleChart = null;
  let statusChart = null;

  function renderFallbackBars(container, items, maxValue) {
    if (!container) return;
    const safeMax = maxValue > 0 ? maxValue : 1;
    container.innerHTML = items
      .map((item) => {
        const pct = Math.round((item.value / safeMax) * 100);
        return `
          <div class="bar-row">
            <span>${AutoFlowAPI.escapeHtml(item.label)}</span>
            <div class="bar-track">
              <div class="bar-fill" style="width:${pct}%; background:${item.color};"></div>
            </div>
            <span class="bar-count">${item.value}</span>
          </div>`;
      })
      .join("");
  }

  function renderCharts(moduleCounts, successCount, failedCount) {
    const modCanvas = document.getElementById("module-chart");
    const modFallback = document.getElementById("module-chart-fallback");
    const statusCanvas = document.getElementById("status-chart");
    const statusFallback = document.getElementById("status-chart-fallback");

    const modItems = MODULES.map((m) => ({
      label: m.label,
      value: moduleCounts[m.key] || 0,
      color: m.color,
    }));
    const total = successCount + failedCount;

    // Fallback HTML charts when Chart.js CDN is unavailable (e.g., offline)
    if (typeof window.Chart !== "function") {
      modCanvas.classList.add("hidden");
      modFallback.classList.remove("hidden");
      renderFallbackBars(modFallback, modItems, Math.max(...modItems.map((i) => i.value), 0));

      statusCanvas.classList.add("hidden");
      statusFallback.classList.remove("hidden");
      renderFallbackBars(
        statusFallback,
        [
          { label: "Successful", value: successCount, color: "#059669" },
          { label: "Failed", value: failedCount, color: "#dc2626" },
        ],
        Math.max(total, 1)
      );
      return;
    }

    modCanvas.classList.remove("hidden");
    modFallback.classList.add("hidden");
    statusCanvas.classList.remove("hidden");
    statusFallback.classList.add("hidden");

    if (moduleChart) moduleChart.destroy();
    moduleChart = new window.Chart(modCanvas, {
      type: "bar",
      data: {
        labels: modItems.map((i) => i.label),
        datasets: [
          {
            label: "Operations",
            data: modItems.map((i) => i.value),
            backgroundColor: modItems.map((i) => i.color),
            borderRadius: 6,
            maxBarThickness: 42,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          y: { beginAtZero: true, ticks: { precision: 0 }, grid: { color: "#f1f5f9" } },
          x: { grid: { display: false } },
        },
      },
    });

    if (statusChart) statusChart.destroy();
    const chartData = total > 0 ? [successCount, failedCount] : [1];
    const chartColors = total > 0 ? ["#059669", "#dc2626"] : ["#e2e8f0"];
    const chartLabels = total > 0 ? ["Successful", "Failed"] : ["No data yet"];

    statusChart = new window.Chart(statusCanvas, {
      type: "doughnut",
      data: {
        labels: chartLabels,
        datasets: [
          {
            data: chartData,
            backgroundColor: chartColors,
            borderWidth: 0,
            hoverOffset: 4,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        cutout: "66%",
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 12, padding: 14 } },
        },
      },
    });
  }

  function renderRecentTable(records) {
    const container = document.getElementById("dashboard-recent-container");
    if (!container) return;

    if (!records || records.length === 0) {
      container.innerHTML = `<div class="empty-state">No automation operations recorded yet. Run any module to see live activity here.</div>`;
      return;
    }

    const rows = records
      .map((rec) => {
        const statusClass = rec.status === "success" ? "badge-success" : "badge-failed";
        return `
          <tr class="clickable-row" data-op-id="${AutoFlowAPI.escapeHtml(rec.operation_id)}">
            <td><span class="badge badge-module">${AutoFlowAPI.escapeHtml(rec.module)}</span></td>
            <td>${AutoFlowAPI.escapeHtml(rec.operation_type)}</td>
            <td><span class="badge ${statusClass}">${AutoFlowAPI.escapeHtml(rec.status)}</span></td>
            <td>${AutoFlowAPI.escapeHtml(rec.summary || "—")}</td>
            <td class="mono">${AutoFlowAPI.escapeHtml(AutoFlowAPI.formatDuration(rec.execution_duration_ms))}</td>
            <td>${AutoFlowAPI.escapeHtml(AutoFlowAPI.formatDate(rec.timestamp))}</td>
          </tr>`;
      })
      .join("");

    container.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Module</th>
            <th>Operation</th>
            <th>Status</th>
            <th>Summary</th>
            <th>Duration</th>
            <th>Timestamp</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;

    container.querySelectorAll("tr.clickable-row").forEach((row) => {
      row.addEventListener("click", () => {
        if (window.HistoryView && typeof window.HistoryView.openDetail === "function") {
          window.HistoryView.openDetail(row.dataset.opId);
        }
      });
    });
  }

  async function loadDashboard() {
    const updatedLabel = document.getElementById("dashboard-last-updated");
    const container = document.getElementById("dashboard-recent-container");

    try {
      const [recentRes, successRes, failedRes, ...moduleResults] = await Promise.all([
        AutoFlowAPI.getHistory({ page: 1, page_size: 8 }),
        AutoFlowAPI.getHistory({ status: "success", page: 1, page_size: 1 }),
        AutoFlowAPI.getHistory({ status: "failed", page: 1, page_size: 1 }),
        ...MODULES.map((m) => AutoFlowAPI.getHistory({ module: m.key, page: 1, page_size: 1 })),
      ]);

      const total = recentRes.total_count || 0;
      const success = successRes.total_count || 0;
      const failed = failedRes.total_count || 0;
      const successRate = total > 0 ? `${((success / total) * 100).toFixed(1)}%` : "—";

      const moduleCounts = {};
      let activeModules = 0;
      MODULES.forEach((m, idx) => {
        const count = moduleResults[idx].total_count || 0;
        moduleCounts[m.key] = count;
        if (count > 0) activeModules += 1;
      });

      document.getElementById("kpi-total").textContent = String(total);
      document.getElementById("kpi-success").textContent = String(success);
      document.getElementById("kpi-success-rate").textContent = `Success rate: ${successRate}`;
      document.getElementById("kpi-failed").textContent = String(failed);
      document.getElementById("kpi-modules").textContent = String(activeModules);

      renderCharts(moduleCounts, success, failed);
      renderRecentTable(recentRes.records);

      if (updatedLabel) {
        updatedLabel.textContent = `Last synced: ${new Date().toLocaleTimeString()}`;
      }
    } catch (err) {
      document.getElementById("kpi-total").textContent = "—";
      document.getElementById("kpi-success").textContent = "—";
      document.getElementById("kpi-success-rate").textContent = "Success rate: —";
      document.getElementById("kpi-failed").textContent = "—";
      document.getElementById("kpi-modules").textContent = "—";
      if (container) {
        container.innerHTML = `<div class="empty-state">${AutoFlowAPI.escapeHtml(err.message)}</div>`;
      }
    }
  }

  function init() {
    const refreshBtn = document.getElementById("dashboard-refresh-btn");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", loadDashboard);
    }
  }

  window.DashboardView = { init, refresh: loadDashboard };
})();
