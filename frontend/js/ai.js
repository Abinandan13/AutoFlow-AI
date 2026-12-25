/**
 * AutoFlow AI — AI Processing view (Text Summarization & Content Generation).
 */
(function () {
  "use strict";

  function init() {
    const tabButtons = document.querySelectorAll("[data-ai-tab]");
    tabButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.aiTab;
        tabButtons.forEach((b) => {
          const active = b.dataset.aiTab === target;
          b.classList.toggle("active", active);
          b.setAttribute("aria-selected", String(active));
        });
        document.getElementById("ai-panel-summarize").classList.toggle("active", target === "summarize");
        document.getElementById("ai-panel-generate").classList.toggle("active", target === "generate");
      });
    });

    bindPanel({
      formId: "ai-summarize-form",
      inputId: "ai-summarize-input",
      countId: "ai-summarize-count",
      maxLen: 20000,
      submitId: "ai-summarize-submit",
      clearId: "ai-summarize-clear",
      copyId: "ai-summarize-copy",
      errorId: "ai-summarize-error",
      outputId: "ai-summarize-output",
      emptyText: "Submit text on the left to view the AI summary here.",
      loadingText: "Summarizing...",
      apiCall: (value) => AutoFlowAPI.summarizeText(value),
    });

    bindPanel({
      formId: "ai-generate-form",
      inputId: "ai-generate-input",
      countId: "ai-generate-count",
      maxLen: 5000,
      submitId: "ai-generate-submit",
      clearId: "ai-generate-clear",
      copyId: "ai-generate-copy",
      errorId: "ai-generate-error",
      outputId: "ai-generate-output",
      emptyText: "Enter a prompt on the left to view the generated content here.",
      loadingText: "Generating...",
      apiCall: (value) => AutoFlowAPI.generateContent(value),
    });
  }

  function bindPanel(cfg) {
    const form = document.getElementById(cfg.formId);
    const input = document.getElementById(cfg.inputId);
    const count = document.getElementById(cfg.countId);
    const submitBtn = document.getElementById(cfg.submitId);
    const clearBtn = document.getElementById(cfg.clearId);
    const copyBtn = document.getElementById(cfg.copyId);
    const errorEl = document.getElementById(cfg.errorId);
    const outputEl = document.getElementById(cfg.outputId);

    const updateCount = () => {
      count.textContent = `${input.value.length.toLocaleString()} / ${cfg.maxLen.toLocaleString()} characters`;
    };

    input.addEventListener("input", updateCount);
    updateCount();

    clearBtn.addEventListener("click", () => {
      input.value = "";
      updateCount();
      outputEl.textContent = cfg.emptyText;
      outputEl.classList.add("empty");
      copyBtn.classList.add("hidden");
      AutoFlowAPI.showInlineError(errorEl, "");
    });

    copyBtn.addEventListener("click", () => {
      AutoFlowAPI.copyToClipboard(outputEl.textContent, "Output copied to clipboard");
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      AutoFlowAPI.showInlineError(errorEl, "");

      const value = input.value.trim();
      if (!value) {
        AutoFlowAPI.showInlineError(errorEl, "Input cannot be empty.");
        return;
      }

      AutoFlowAPI.setButtonLoading(submitBtn, true, cfg.loadingText);
      try {
        const res = await cfg.apiCall(value);
        outputEl.textContent = res.result || "";
        outputEl.classList.remove("empty");
        copyBtn.classList.remove("hidden");
        AutoFlowAPI.showToast(res.message || "Completed successfully", "success");
      } catch (err) {
        AutoFlowAPI.showInlineError(errorEl, err.message);
      } finally {
        AutoFlowAPI.setButtonLoading(submitBtn, false);
      }
    });
  }

  window.AIView = { init };
})();
