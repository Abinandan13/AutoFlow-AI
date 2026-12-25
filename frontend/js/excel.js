/**
 * AutoFlow AI — Excel Automation view (Upload, Worksheet Tabs, Stats, Download).
 */
(function () {
  "use strict";

  const MAX_BYTES = 10 * 1024 * 1024;
  let selectedFile = null;
  let currentWorkbook = null;

  function renderWorksheet(ws) {
    const contentEl = document.getElementById("excel-sheet-content");
    if (!ws) return;

    const totalMissing = Object.values(ws.missing_values || {}).reduce((sum, n) => sum + Number(n || 0), 0);
    const numCols = Object.entries(ws.numeric_statistics || {});

    const summaryCards = `
      <div class="excel-stats-grid">
        <div class="excel-mini-card">
          <div class="kpi-label">Rows</div>
          <div class="kpi-value small">${ws.total_rows}</div>
        </div>
        <div class="excel-mini-card">
          <div class="kpi-label">Columns</div>
          <div class="kpi-value small">${ws.total_columns}</div>
        </div>
        <div class="excel-mini-card">
          <div class="kpi-label">Missing Values</div>
          <div class="kpi-value small">${totalMissing}</div>
        </div>
        <div class="excel-mini-card">
          <div class="kpi-label">Duplicate Rows</div>
          <div class="kpi-value small">${ws.duplicate_rows}</div>
        </div>
      </div>`;

    if (ws.is_empty && ws.total_columns === 0) {
      contentEl.innerHTML = `${summaryCards}<div class="empty-state">This worksheet is completely empty.</div>`;
      return;
    }

    const missingEntries = Object.entries(ws.missing_values || {});
    const missingTable = missingEntries.length
      ? `<table>
          <thead><tr><th>Column</th><th>Missing Count</th></tr></thead>
          <tbody>
            ${missingEntries
              .map(
                ([col, count]) =>
                  `<tr><td>${AutoFlowAPI.escapeHtml(col)}</td><td><span class="badge ${count > 0 ? "badge-warning" : "badge-success"}">${count}</span></td></tr>`
              )
              .join("")}
          </tbody>
        </table>`
      : `<div class="empty-state">No columns found.</div>`;

    const statsTable = numCols.length
      ? `<table>
          <thead><tr><th>Numeric Column</th><th>Count</th><th>Mean</th><th>Min</th><th>Max</th></tr></thead>
          <tbody>
            ${numCols
              .map(
                ([col, st]) => `
                  <tr>
                    <td>${AutoFlowAPI.escapeHtml(col)}</td>
                    <td class="mono">${st.count}</td>
                    <td class="mono">${st.mean ?? "—"}</td>
                    <td class="mono">${st.min ?? "—"}</td>
                    <td class="mono">${st.max ?? "—"}</td>
                  </tr>`
              )
              .join("")}
          </tbody>
        </table>`
      : `<div class="empty-state">No numeric columns detected in this worksheet.</div>`;

    const previewRows = ws.preview || [];
    const previewTable = previewRows.length
      ? `<table>
          <thead><tr>${ws.columns.map((c) => `<th>${AutoFlowAPI.escapeHtml(c)}</th>`).join("")}</tr></thead>
          <tbody>
            ${previewRows
              .map(
                (row) =>
                  `<tr>${ws.columns
                    .map((c) => `<td>${row[c] === null || row[c] === undefined ? '<span class="muted-text">null</span>' : AutoFlowAPI.escapeHtml(row[c])}</td>`)
                    .join("")}</tr>`
              )
              .join("")}
          </tbody>
        </table>`
      : `<div class="empty-state">Header row found, but no data rows exist in this worksheet.</div>`;

    contentEl.innerHTML = `
      ${summaryCards}
      <div class="split-grid">
        <div class="excel-section">
          <h3>Missing Values by Column</h3>
          <div class="table-responsive">${missingTable}</div>
        </div>
        <div class="excel-section">
          <h3>Numeric Column Statistics</h3>
          <div class="table-responsive">${statsTable}</div>
        </div>
      </div>
      <div class="excel-section">
        <h3>Data Preview (First ${Math.min(previewRows.length, 10)} Rows)</h3>
        <div class="table-responsive">${previewTable}</div>
      </div>`;
  }

  function renderWorkbook(data) {
    currentWorkbook = data;
    document.getElementById("excel-workbook-title").textContent = data.original_filename;
    document.getElementById("excel-workbook-meta").textContent = `${data.total_worksheets} worksheet(s) analyzed`;

    const downloadLink = document.getElementById("excel-download-link");
    downloadLink.href = AutoFlowAPI.getExcelDownloadUrl(data.document_id);
    downloadLink.setAttribute("download", `${data.document_id}_report.xlsx`);

    const tabsEl = document.getElementById("excel-sheet-tabs");
    const sheets = data.worksheets || [];
    tabsEl.innerHTML = sheets
      .map(
        (ws, idx) =>
          `<button type="button" class="tab-btn ${idx === 0 ? "active" : ""}" data-sheet-idx="${idx}">${AutoFlowAPI.escapeHtml(ws.name)}</button>`
      )
      .join("");

    tabsEl.querySelectorAll("[data-sheet-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.sheetIdx);
        tabsEl.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        renderWorksheet(currentWorkbook.worksheets[idx]);
      });
    });

    if (sheets.length > 0) {
      renderWorksheet(sheets[0]);
    }
    document.getElementById("excel-result-section").classList.remove("hidden");
  }

  function init() {
    const form = document.getElementById("excel-upload-form");
    const dropzone = document.getElementById("excel-dropzone");
    const fileInput = document.getElementById("excel-file-input");
    const selectedLabel = document.getElementById("excel-selected-name");
    const submitBtn = document.getElementById("excel-submit-btn");
    const clearBtn = document.getElementById("excel-clear-btn");
    const errorEl = document.getElementById("excel-error");

    AutoFlowAPI.setupDropzone(dropzone, fileInput, (files) => {
      AutoFlowAPI.showInlineError(errorEl, "");
      const file = files[0];
      if (!file.name.toLowerCase().endsWith(".xlsx")) {
        AutoFlowAPI.showInlineError(errorEl, "Only .xlsx Excel workbooks are supported.");
        selectedFile = null;
        submitBtn.disabled = true;
        return;
      }
      if (file.size === 0) {
        AutoFlowAPI.showInlineError(errorEl, "The selected Excel file is empty.");
        selectedFile = null;
        submitBtn.disabled = true;
        return;
      }
      if (file.size > MAX_BYTES) {
        AutoFlowAPI.showInlineError(errorEl, "Excel file exceeds the 10 MB maximum size.");
        selectedFile = null;
        submitBtn.disabled = true;
        return;
      }
      selectedFile = file;
      selectedLabel.textContent = `${file.name} (${AutoFlowAPI.formatBytes(file.size)})`;
      submitBtn.disabled = false;
    });

    clearBtn.addEventListener("click", () => {
      selectedFile = null;
      currentWorkbook = null;
      fileInput.value = "";
      selectedLabel.textContent = "Only .xlsx files up to 10 MB are accepted";
      submitBtn.disabled = true;
      AutoFlowAPI.showInlineError(errorEl, "");
      document.getElementById("excel-result-section").classList.add("hidden");
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!selectedFile) return;

      AutoFlowAPI.showInlineError(errorEl, "");
      AutoFlowAPI.setButtonLoading(submitBtn, true, "Analyzing...");
      try {
        const data = await AutoFlowAPI.uploadExcel(selectedFile);
        renderWorkbook(data);
        AutoFlowAPI.showToast(data.message || "Workbook analyzed successfully", "success");
      } catch (err) {
        AutoFlowAPI.showInlineError(errorEl, err.message);
      } finally {
        AutoFlowAPI.setButtonLoading(submitBtn, false);
        submitBtn.disabled = !selectedFile;
      }
    });
  }

  window.ExcelView = { init };
})();
