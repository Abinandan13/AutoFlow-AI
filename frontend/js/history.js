/**
 * AutoFlow AI — Persistent Automation History view with filters, pagination, and details modal.
 */
(function () {
  "use strict";

  const state = {
    page: 1,
    page_size: 20,
    module: "",
    status: "",
    start_date: "",
    end_date: "",
  };

  async function loadHistory() {
    const container = document.getElementById("history-table-container");
    const countLabel = document.getElementById("history-count-label");
    const pageInfo = document.getElementById("history-page-info");
    const prevBtn = document.getElementById("history-prev-btn");
    const nextBtn = document.getElementById("history-next-btn");
    const errorEl = document.getElementById("history-error");

    AutoFlowAPI.showInlineError(errorEl, "");

    try {
      const data = await AutoFlowAPI.getHistory(state);
      const total = data.total_count || 0;
      const totalPages = Math.max(1, Math.ceil(total / data.page_size));

      countLabel.textContent = `${total} matching operation(s)`;
      pageInfo.textContent = `Page ${data.page} of ${totalPages}`;
      prevBtn.disabled = data.page <= 1;
      nextBtn.disabled = data.page >= totalPages;

      const records = data.records || [];
      if (records.length === 0) {
        container.innerHTML = `<div class="empty-state">No automation history records match your filters.</div>`;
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
        row.addEventListener("click", () => openDetail(row.dataset.opId));
      });
    } catch (err) {
      AutoFlowAPI.showInlineError(errorEl, err.message);
      container.innerHTML = `<div class="empty-state">Unable to load history records.</div>`;
    }
  }

  async function openDetail(operationId) {
    const modal = document.getElementById("history-detail-modal");
    const body = document.getElementById("history-modal-body");
    body.innerHTML = `<div class="empty-state">Loading details...</div>`;
    modal.classList.remove("hidden");

    try {
      const res = await AutoFlowAPI.getHistoryDetail(operationId);
      const rec = res.record;
      const statusClass = rec.status === "success" ? "badge-success" : "badge-failed";
      body.innerHTML = `
        <div class="detail-grid">
          <div class="detail-label">Operation ID</div>
          <div class="detail-value mono">${AutoFlowAPI.escapeHtml(rec.operation_id)}</div>
          <div class="detail-label">Module</div>
          <div class="detail-value"><span class="badge badge-module">${AutoFlowAPI.escapeHtml(rec.module)}</span></div>
          <div class="detail-label">Operation Type</div>
          <div class="detail-value">${AutoFlowAPI.escapeHtml(rec.operation_type)}</div>
          <div class="detail-label">Status</div>
          <div class="detail-value"><span class="badge ${statusClass}">${AutoFlowAPI.escapeHtml(rec.status)}</span></div>
          <div class="detail-label">Timestamp</div>
          <div class="detail-value">${AutoFlowAPI.escapeHtml(AutoFlowAPI.formatDate(rec.timestamp))}</div>
          <div class="detail-label">Duration</div>
          <div class="detail-value mono">${AutoFlowAPI.escapeHtml(AutoFlowAPI.formatDuration(rec.execution_duration_ms))}</div>
          <div class="detail-label">Resource ID</div>
          <div class="detail-value mono">${AutoFlowAPI.escapeHtml(rec.resource_id || "—")}</div>
          <div class="detail-label">Summary</div>
          <div class="detail-value">${AutoFlowAPI.escapeHtml(rec.summary || "—")}</div>
        </div>`;
    } catch (err) {
      body.innerHTML = `<div class="inline-error">${AutoFlowAPI.escapeHtml(err.message)}</div>`;
    }
  }

  function init() {
    const form = document.getElementById("history-filter-form");
    const moduleSelect = document.getElementById("history-filter-module");
    const statusSelect = document.getElementById("history-filter-status");
    const startInput = document.getElementById("history-filter-start");
    const endInput = document.getElementById("history-filter-end");
    const resetBtn = document.getElementById("history-filter-reset");
    const pageSizeSelect = document.getElementById("history-page-size");
    const prevBtn = document.getElementById("history-prev-btn");
    const nextBtn = document.getElementById("history-next-btn");

    form.addEventListener("submit", (event) => {
      event.preventDefault();
      state.module = moduleSelect.value;
      state.status = statusSelect.value;
      state.start_date = startInput.value;
      state.end_date = endInput.value;
      state.page = 1;
      loadHistory();
    });

    resetBtn.addEventListener("click", () => {
      form.reset();
      state.module = "";
      state.status = "";
      state.start_date = "";
      state.end_date = "";
      state.page = 1;
      loadHistory();
    });

    pageSizeSelect.addEventListener("change", () => {
      state.page_size = Number(pageSizeSelect.value);
      state.page = 1;
      loadHistory();
    });

    prevBtn.addEventListener("click", () => {
      if (state.page > 1) {
        state.page -= 1;
        loadHistory();
      }
    });

    nextBtn.addEventListener("click", () => {
      state.page += 1;
      loadHistory();
    });
  }

  window.HistoryView = { init, refresh: loadHistory, openDetail };
})();
