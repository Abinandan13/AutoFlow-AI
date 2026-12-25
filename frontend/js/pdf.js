/**
 * AutoFlow AI — PDF Automation view (Upload, Extract, Page-by-Page, Download).
 */
(function () {
  "use strict";

  const MAX_BYTES = 10 * 1024 * 1024;
  let selectedFile = null;
  let currentExtractedText = "";

  function init() {
    const form = document.getElementById("pdf-upload-form");
    const dropzone = document.getElementById("pdf-dropzone");
    const fileInput = document.getElementById("pdf-file-input");
    const selectedLabel = document.getElementById("pdf-selected-name");
    const submitBtn = document.getElementById("pdf-submit-btn");
    const clearBtn = document.getElementById("pdf-clear-btn");
    const errorEl = document.getElementById("pdf-error");
    const resultSection = document.getElementById("pdf-result-section");
    const copyBtn = document.getElementById("pdf-copy-btn");
    const tabButtons = document.querySelectorAll("[data-pdf-view]");

    const resetSelection = () => {
      selectedFile = null;
      fileInput.value = "";
      selectedLabel.textContent = "Only .pdf files up to 10 MB are accepted";
      submitBtn.disabled = true;
      AutoFlowAPI.showInlineError(errorEl, "");
      resultSection.classList.add("hidden");
      currentExtractedText = "";
    };

    AutoFlowAPI.setupDropzone(dropzone, fileInput, (files) => {
      AutoFlowAPI.showInlineError(errorEl, "");
      const file = files[0];
      if (!file.name.toLowerCase().endsWith(".pdf")) {
        AutoFlowAPI.showInlineError(errorEl, "Only .pdf files are allowed.");
        selectedFile = null;
        submitBtn.disabled = true;
        return;
      }
      if (file.size === 0) {
        AutoFlowAPI.showInlineError(errorEl, "The selected PDF file is empty.");
        selectedFile = null;
        submitBtn.disabled = true;
        return;
      }
      if (file.size > MAX_BYTES) {
        AutoFlowAPI.showInlineError(errorEl, "PDF file exceeds the 10 MB maximum size.");
        selectedFile = null;
        submitBtn.disabled = true;
        return;
      }
      selectedFile = file;
      selectedLabel.textContent = `${file.name} (${AutoFlowAPI.formatBytes(file.size)})`;
      submitBtn.disabled = false;
    });

    clearBtn.addEventListener("click", resetSelection);

    copyBtn.addEventListener("click", () => {
      if (currentExtractedText) {
        AutoFlowAPI.copyToClipboard(currentExtractedText, "Extracted text copied");
      }
    });

    tabButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.pdfView;
        tabButtons.forEach((b) => b.classList.toggle("active", b.dataset.pdfView === mode));
        document.getElementById("pdf-combined-output").classList.toggle("hidden", mode !== "combined");
        document.getElementById("pdf-pages-output").classList.toggle("hidden", mode !== "pages");
      });
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (!selectedFile) return;

      AutoFlowAPI.showInlineError(errorEl, "");
      AutoFlowAPI.setButtonLoading(submitBtn, true, "Extracting...");
      try {
        const data = await AutoFlowAPI.uploadPdf(selectedFile);
        currentExtractedText = data.extracted_text || "";

        document.getElementById("pdf-meta-name").textContent = data.original_filename;
        document.getElementById("pdf-meta-pages").textContent = String(data.total_pages);
        document.getElementById("pdf-meta-words").textContent = Number(data.total_words).toLocaleString();
        document.getElementById("pdf-combined-output").textContent = currentExtractedText;

        const pagesContainer = document.getElementById("pdf-pages-output");
        pagesContainer.innerHTML = (data.page_wise_text || [])
          .map(
            (page) => `
              <div class="page-item">
                <div class="page-item-header">
                  <span>Page ${page.page_number}</span>
                  <span>${page.word_count} word(s)</span>
                </div>
                <div class="page-item-body">${AutoFlowAPI.escapeHtml(page.text || "(No text on this page)")}</div>
              </div>`
          )
          .join("");

        const downloadLink = document.getElementById("pdf-download-link");
        downloadLink.href = AutoFlowAPI.getPdfDownloadUrl(data.document_id);
        downloadLink.setAttribute("download", `${data.document_id}.txt`);

        resultSection.classList.remove("hidden");
        AutoFlowAPI.showToast(data.message || "PDF extracted successfully", "success");
      } catch (err) {
        AutoFlowAPI.showInlineError(errorEl, err.message);
      } finally {
        AutoFlowAPI.setButtonLoading(submitBtn, false);
        submitBtn.disabled = !selectedFile;
      }
    });
  }

  window.PDFView = { init };
})();
