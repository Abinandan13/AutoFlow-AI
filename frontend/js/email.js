/**
 * AutoFlow AI — Email Draft Generator view (Draft only, separate subject/body copy).
 */
(function () {
  "use strict";

  let selectedTone = "Professional";
  let currentSubject = "";
  let currentBody = "";

  function init() {
    const form = document.getElementById("email-form");
    const descriptionInput = document.getElementById("email-description");
    const recipientInput = document.getElementById("email-recipient");
    const instructionsInput = document.getElementById("email-instructions");
    const toneButtons = document.querySelectorAll("#email-tone-group [data-tone]");
    const submitBtn = document.getElementById("email-submit-btn");
    const clearBtn = document.getElementById("email-clear-btn");
    const errorEl = document.getElementById("email-error");
    const emptyState = document.getElementById("email-empty-state");
    const resultPanel = document.getElementById("email-result-panel");
    const subjectOutput = document.getElementById("email-subject-output");
    const bodyOutput = document.getElementById("email-body-output");
    const toneSubtitle = document.getElementById("email-result-tone");
    const copySubjectBtn = document.getElementById("email-copy-subject");
    const copyBodyBtn = document.getElementById("email-copy-body");

    toneButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        selectedTone = btn.dataset.tone;
        toneButtons.forEach((b) => b.classList.toggle("active", b.dataset.tone === selectedTone));
      });
    });

    copySubjectBtn.addEventListener("click", () => {
      if (currentSubject) {
        AutoFlowAPI.copyToClipboard(currentSubject, "Subject copied to clipboard");
      }
    });

    copyBodyBtn.addEventListener("click", () => {
      if (currentBody) {
        AutoFlowAPI.copyToClipboard(currentBody, "Email body copied to clipboard");
      }
    });

    clearBtn.addEventListener("click", () => {
      form.reset();
      selectedTone = "Professional";
      toneButtons.forEach((b) => b.classList.toggle("active", b.dataset.tone === "Professional"));
      currentSubject = "";
      currentBody = "";
      AutoFlowAPI.showInlineError(errorEl, "");
      resultPanel.classList.add("hidden");
      emptyState.classList.remove("hidden");
      toneSubtitle.textContent = "Missing details use bracketed placeholders";
    });

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      AutoFlowAPI.showInlineError(errorEl, "");

      const description = descriptionInput.value.trim();
      if (!description) {
        AutoFlowAPI.showInlineError(errorEl, "Please describe the email you want to draft.");
        return;
      }

      const payload = {
        description,
        tone: selectedTone,
      };
      const recipient = recipientInput.value.trim();
      const extra = instructionsInput.value.trim();
      if (recipient) payload.recipient_context = recipient;
      if (extra) payload.additional_instructions = extra;

      AutoFlowAPI.setButtonLoading(submitBtn, true, "Drafting...");
      try {
        const res = await AutoFlowAPI.generateEmail(payload);
        currentSubject = res.subject || "";
        currentBody = res.body || "";

        subjectOutput.textContent = currentSubject;
        bodyOutput.textContent = currentBody;
        toneSubtitle.textContent = `Tone: ${res.tone} • Draft ready (not sent)`;

        emptyState.classList.add("hidden");
        resultPanel.classList.remove("hidden");
        AutoFlowAPI.showToast(res.message || "Email draft generated", "success");
      } catch (err) {
        AutoFlowAPI.showInlineError(errorEl, err.message);
      } finally {
        AutoFlowAPI.setButtonLoading(submitBtn, false);
      }
    });
  }

  window.EmailView = { init };
})();
