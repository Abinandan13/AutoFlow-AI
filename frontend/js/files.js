/**
 * AutoFlow AI — Smart File Organizer view (Multi-file upload & runtime history).
 */
(function () {
  "use strict";

  const MAX_FILES = 50;
  let queuedFiles = [];

  function renderQueue() {
    const queueEl = document.getElementById("files-queue-list");
    const submitBtn = document.getElementById("files-submit-btn");

    if (queuedFiles.length === 0) {
      queueEl.innerHTML = "";
      queueEl.classList.add("hidden");
      submitBtn.disabled = true;
      return;
    }

    queueEl.classList.remove("hidden");
    submitBtn.disabled = false;
    queueEl.innerHTML = queuedFiles
      .map(
        (file, idx) => `
          <div class="queue-item">
            <div class="queue-item-info">
              <span class="queue-item-name">${AutoFlowAPI.escapeHtml(file.name)}</span>
              <span class="muted-text">${AutoFlowAPI.formatBytes(file.size)}</span>
            </div>
            <button type="button" class="icon-btn" data-remove-idx="${idx}" aria-label="Remove file">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
            </button>
          </div>`
      )
      .join("");

    queueEl.querySelectorAll("[data-remove-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.removeIdx);
        queuedFiles.splice(idx, 1);
        renderQueue();
      });
    });
  }

  function renderResults(data) {
    const card = document.getElementById("files-results-card");
    const summary = document.getElementById("files-results-summary");
    const container = document.getElementById("files-results-table");

    summary.textContent = `${data.organized_count} organized, ${data.failed_count} failed out of ${data.total_files} file(s)`;

    const rows = (data.results || [])
      .map((item) => {
        const badgeClass = item.status === "organized" ? "badge-success" : "badge-failed";
        return `
          <tr>
            <td>${AutoFlowAPI.escapeHtml(item.original_filename)}</td>
            <td>${item.category ? `<span class="badge badge-module">${AutoFlowAPI.escapeHtml(item.category)}</span>` : "—"}</td>
            <td class="mono">${AutoFlowAPI.escapeHtml(item.stored_filename || "—")}</td>
            <td class="mono">${item.file_size !== null && item.file_size !== undefined ? AutoFlowAPI.formatBytes(item.file_size) : "—"}</td>
            <td><span class="badge ${badgeClass}">${AutoFlowAPI.escapeHtml(item.status)}</span></td>
            <td>${AutoFlowAPI.escapeHtml(item.message || "")}</td>
          </tr>`;
      })
      .join("");

    container.innerHTML = `
      <table>
        <thead>
          <tr>
            <th>Original Filename</th>
            <th>Category</th>
            <th>Stored Filename</th>
            <th>Size</th>
            <th>Status</th>
            <th>Message</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;

    card.classList.remove("hidden");
  }

  async function loadRuntimeHistory() {
    const container = document.getElementById("files-history-container");
    if (!container) return;

    try {
      const data = await AutoFlowAPI.getFileHistory();
      const history = data.history || [];
      if (history.length === 0) {
        container.innerHTML = `<div class="empty-state">No files organized during this runtime yet.</div>`;
        return;
      }

      const rows = history
        .map(
          (entry) => `
            <tr>
              <td>${AutoFlowAPI.escapeHtml(entry.original_filename)}</td>
              <td><span class="badge badge-module">${AutoFlowAPI.escapeHtml(entry.category)}</span></td>
              <td class="mono">${AutoFlowAPI.escapeHtml(entry.stored_filename)}</td>
              <td class="mono">${AutoFlowAPI.formatBytes(entry.file_size)}</td>
              <td><span class="badge badge-success">${AutoFlowAPI.escapeHtml(entry.status)}</span></td>
              <td>${AutoFlowAPI.escapeHtml(AutoFlowAPI.formatDate(entry.timestamp))}</td>
            </tr>`
        )
        .join("");

      container.innerHTML = `
        <table>
          <thead>
            <tr>
              <th>Original Filename</th>
              <th>Category</th>
              <th>Stored Filename</th>
              <th>Size</th>
              <th>Status</th>
              <th>Timestamp</th>
            </tr>
          </thead>
          <tbody>${rows}</tbody>
        </table>`;
    } catch (err) {
      container.innerHTML = `<div class="empty-state">${AutoFlowAPI.escapeHtml(err.message)}</div>`;
    }
  }

  function init() {
    const form = document.getElementById("files-organize-form");
    const dropzone = document.getElementById("files-dropzone");
    const fileInput = document.getElementById("files-file-input");
    const submitBtn = document.getElementById("files-submit-btn");
    const clearBtn = document.getElementById("files-clear-btn");
    const errorEl = document.getElementById("files-error");
    const historyRefreshBtn = document.getElementById("files-history-refresh");

    AutoFlowAPI.setupDropzone(dropzone, fileInput, (files) => {
      AutoFlowAPI.showInlineError(errorEl, "");
      if (queuedFiles.length + files.length > MAX_FILES) {
        AutoFlowAPI.showInlineError(errorEl, `A maximum of ${MAX_FILES} files can be queued per request.`);
        return;
      }
      queuedFiles = queuedFiles.concat(files);
      fileInput.value = "";
      renderQueue();
    });

    clearBtn.addEventListener("click", () => {
      queuedFiles = [];
      fileInput.value = "";
      AutoFlowAPI.showInlineError(errorEl, "");
      renderQueue();
    });

    historyRefreshBtn.addEventListener("click", loadRuntimeHistory);

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (queuedFiles.length === 0) return;

      AutoFlowAPI.showInlineError(errorEl, "");
      AutoFlowAPI.setButtonLoading(submitBtn, true, "Organizing...");
      try {
        const data = await AutoFlowAPI.organizeFiles(queuedFiles);
        renderResults(data);
        queuedFiles = [];
        renderQueue();
        await loadRuntimeHistory();
        const toastType = data.failed_count > 0 ? "default" : "success";
        AutoFlowAPI.showToast(data.message || "Files organized", toastType);
      } catch (err) {
        AutoFlowAPI.showInlineError(errorEl, err.message);
      } finally {
        AutoFlowAPI.setButtonLoading(submitBtn, false);
        submitBtn.disabled = queuedFiles.length === 0;
      }
    });
  }

  window.FilesView = { init, refresh: loadRuntimeHistory };
})();
