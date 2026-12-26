/**
 * AutoFlow AI — Shared API client and UI utilities.
 * No API keys are ever stored or exposed in frontend code.
 */
(function () {
  "use strict";

  const STORAGE_KEY = "autoflow_api_base_url";
  const LOCAL_DEV_PORTS = new Set(["5500", "3000", "5173"]);
  const DEFAULT_LOCAL_BACKEND_URL = "http://127.0.0.1:8000";

  function computeDefaultBaseUrl() {
    if (window.AUTOFLOW_API_BASE_URL) {
      return String(window.AUTOFLOW_API_BASE_URL).replace(/\/+$/, "");
    }
    const { protocol, port } = window.location;
    if (protocol === "file:" || LOCAL_DEV_PORTS.has(port)) {
      return DEFAULT_LOCAL_BACKEND_URL;
    }
    // Use relative API paths when served by FastAPI (e.g. Render or http://127.0.0.1:8000)
    return "";
  }

  function getBaseUrl() {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved && saved.trim()) {
      return saved.trim().replace(/\/+$/, "");
    }
    return computeDefaultBaseUrl();
  }

  function setBaseUrl(url) {
    const cleaned = String(url || "").trim().replace(/\/+$/, "");
    if (!cleaned) {
      window.localStorage.removeItem(STORAGE_KEY);
      return computeDefaultBaseUrl();
    }
    window.localStorage.setItem(STORAGE_KEY, cleaned);
    return cleaned;
  }

  function resetBaseUrl() {
    window.localStorage.removeItem(STORAGE_KEY);
    return computeDefaultBaseUrl();
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatDate(isoString) {
    if (!isoString) return "—";
    const parsed = new Date(isoString);
    if (Number.isNaN(parsed.getTime())) return String(isoString);
    return parsed.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function formatDuration(ms) {
    if (typeof ms !== "number" || Number.isNaN(ms)) return "—";
    if (ms < 1000) return `${Math.round(ms)} ms`;
    return `${(ms / 1000).toFixed(2)} s`;
  }

  function formatBytes(bytes) {
    if (typeof bytes !== "number" || Number.isNaN(bytes) || bytes < 0) return "—";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function showToast(message, type = "default") {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = `toast ${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    window.setTimeout(() => {
      toast.remove();
    }, 3200);
  }

  function setButtonLoading(button, isLoading, loadingLabel) {
    if (!button) return;
    if (!button.dataset.originalLabel) {
      button.dataset.originalLabel = button.textContent.trim();
    }
    button.disabled = isLoading;
    if (isLoading) {
      button.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>${escapeHtml(loadingLabel)}</span>`;
    } else {
      button.innerHTML = `<span class="btn-text">${escapeHtml(button.dataset.originalLabel)}</span>`;
    }
  }

  function showInlineError(el, message) {
    if (!el) return;
    if (!message) {
      el.textContent = "";
      el.classList.add("hidden");
      return;
    }
    el.textContent = message;
    el.classList.remove("hidden");
  }

  async function copyToClipboard(text, successMsg = "Copied to clipboard") {
    try {
      await navigator.clipboard.writeText(text);
      showToast(successMsg, "success");
    } catch {
      const textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      try {
        document.execCommand("copy");
        showToast(successMsg, "success");
      } catch {
        showToast("Unable to copy text", "error");
      } finally {
        textarea.remove();
      }
    }
  }

  async function request(path, options = {}) {
    const baseUrl = getBaseUrl();
    const url = `${baseUrl}${path}`;
    let response;

    try {
      response = await fetch(url, options);
    } catch {
      const err = new Error(
        `Cannot reach AutoFlow AI backend at ${baseUrl}. Make sure the server is running.`
      );
      err.isNetworkError = true;
      throw err;
    }

    let data = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      try {
        data = await response.json();
      } catch {
        data = null;
      }
    }

    if (!response.ok) {
      const message =
        (data && (data.message || data.detail)) ||
        `Request failed with status ${response.status}.`;
      const err = new Error(String(message));
      err.status = response.status;
      err.data = data;
      throw err;
    }

    return data;
  }

  function buildQueryString(params) {
    const qs = new URLSearchParams();
    Object.entries(params || {}).forEach(([key, value]) => {
      if (value !== undefined && value !== null && String(value).trim() !== "") {
        qs.set(key, String(value).trim());
      }
    });
    const str = qs.toString();
    return str ? `?${str}` : "";
  }

  function setupDropzone(dropzoneEl, inputEl, onFilesSelected) {
    if (!dropzoneEl || !inputEl) return;

    dropzoneEl.addEventListener("click", () => inputEl.click());
    dropzoneEl.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        inputEl.click();
      }
    });

    inputEl.addEventListener("change", () => {
      if (inputEl.files && inputEl.files.length > 0) {
        onFilesSelected(Array.from(inputEl.files));
      }
    });

    ["dragenter", "dragover"].forEach((eventName) => {
      dropzoneEl.addEventListener(eventName, (event) => {
        event.preventDefault();
        dropzoneEl.classList.add("dragover");
      });
    });

    ["dragleave", "drop"].forEach((eventName) => {
      dropzoneEl.addEventListener(eventName, (event) => {
        event.preventDefault();
        dropzoneEl.classList.remove("dragover");
      });
    });

    dropzoneEl.addEventListener("drop", (event) => {
      const dropped = event.dataTransfer ? Array.from(event.dataTransfer.files) : [];
      if (dropped.length > 0) {
        onFilesSelected(dropped);
      }
    });
  }

  window.AutoFlowAPI = {
    getBaseUrl,
    setBaseUrl,
    resetBaseUrl,
    defaultFallbackUrl: DEFAULT_LOCAL_BACKEND_URL,
    escapeHtml,
    formatDate,
    formatDuration,
    formatBytes,
    showToast,
    setButtonLoading,
    showInlineError,
    copyToClipboard,
    setupDropzone,

    checkHealth() {
      return request("/api/health");
    },

    summarizeText(text) {
      return request("/api/ai/summarize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
    },

    generateContent(prompt) {
      return request("/api/ai/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt }),
      });
    },

    uploadPdf(file) {
      const formData = new FormData();
      formData.append("file", file);
      return request("/api/pdf/upload", {
        method: "POST",
        body: formData,
      });
    },

    getPdfDownloadUrl(documentId) {
      return `${getBaseUrl()}/api/pdf/${encodeURIComponent(documentId)}/download`;
    },

    uploadExcel(file) {
      const formData = new FormData();
      formData.append("file", file);
      return request("/api/excel/upload", {
        method: "POST",
        body: formData,
      });
    },

    getExcelDownloadUrl(documentId) {
      return `${getBaseUrl()}/api/excel/${encodeURIComponent(documentId)}/download`;
    },

    organizeFiles(files) {
      const formData = new FormData();
      files.forEach((file) => formData.append("files", file));
      return request("/api/files/organize", {
        method: "POST",
        body: formData,
      });
    },

    getFileHistory() {
      return request("/api/files/history");
    },

    generateEmail(payload) {
      return request("/api/email/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
    },

    getHistory(params = {}) {
      return request(`/api/history${buildQueryString(params)}`);
    },

    getHistoryDetail(operationId) {
      return request(`/api/history/${encodeURIComponent(operationId)}`);
    },
  };
})();
