/**
 * AutoFlow AI — Main SPA router, health check, sidebar, and settings modal bootstrap.
 */
(function () {
  "use strict";

  const VIEW_META = {
    dashboard: {
      title: "Dashboard",
      subtitle: "Real-time overview of your automation platform activity",
      onEnter: () => window.DashboardView && window.DashboardView.refresh(),
    },
    ai: {
      title: "AI Processing",
      subtitle: "Summarize long text or generate structured content with OpenAI",
    },
    pdf: {
      title: "PDF Automation",
      subtitle: "Upload PDF documents, inspect page-wise text, and export .txt",
    },
    excel: {
      title: "Excel Automation",
      subtitle: "Analyze .xlsx workbooks and download formatted Excel reports",
    },
    files: {
      title: "Smart File Organizer",
      subtitle: "Categorize multiple uploaded files safely with duplicate protection",
      onEnter: () => window.FilesView && window.FilesView.refresh(),
    },
    email: {
      title: "Email Draft Generator",
      subtitle: "Generate structured email subjects and bodies across four tones",
    },
    history: {
      title: "Automation History",
      subtitle: "Search, filter, and inspect persisted execution logs",
      onEnter: () => window.HistoryView && window.HistoryView.refresh(),
    },
  };

  function closeMobileSidebar() {
    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("sidebar-backdrop").classList.remove("open");
  }

  function navigateTo(viewKey) {
    const key = VIEW_META[viewKey] ? viewKey : "dashboard";
    const meta = VIEW_META[key];

    document.querySelectorAll(".nav-link").forEach((link) => {
      link.classList.toggle("active", link.dataset.view === key);
    });
    document.querySelectorAll(".view").forEach((section) => {
      section.classList.toggle("active", section.id === `view-${key}`);
    });

    document.getElementById("page-title").textContent = meta.title;
    document.getElementById("page-subtitle").textContent = meta.subtitle;
    closeMobileSidebar();

    if (typeof meta.onEnter === "function") {
      meta.onEnter();
    }
  }

  async function checkBackendHealth() {
    const pill = document.getElementById("health-pill");
    const label = document.getElementById("health-label");
    const banner = document.getElementById("api-offline-banner");
    const offlineUrl = document.getElementById("offline-api-url");

    pill.className = "health-pill checking";
    label.textContent = "Checking API...";
    offlineUrl.textContent = AutoFlowAPI.getBaseUrl() || window.location.origin;

    try {
      await AutoFlowAPI.checkHealth();
      pill.className = "health-pill online";
      label.textContent = "API Online";
      banner.classList.add("hidden");
      return true;
    } catch {
      pill.className = "health-pill offline";
      label.textContent = "API Offline";
      banner.classList.remove("hidden");
      return false;
    }
  }

  function closeAllModals() {
    document.querySelectorAll(".modal").forEach((modal) => modal.classList.add("hidden"));
  }

  function openSettingsModal() {
    const input = document.getElementById("api-base-url-input");
    input.value = AutoFlowAPI.getBaseUrl() || window.location.origin;
    document.getElementById("settings-modal").classList.remove("hidden");
  }

  function init() {
    // Initialize feature modules
    window.DashboardView.init();
    window.AIView.init();
    window.PDFView.init();
    window.ExcelView.init();
    window.FilesView.init();
    window.EmailView.init();
    window.HistoryView.init();

    // Mobile sidebar controls
    document.getElementById("menu-toggle").addEventListener("click", () => {
      document.getElementById("sidebar").classList.add("open");
      document.getElementById("sidebar-backdrop").classList.add("open");
    });
    document.getElementById("sidebar-close").addEventListener("click", closeMobileSidebar);
    document.getElementById("sidebar-backdrop").addEventListener("click", closeMobileSidebar);

    // Modals & settings
    document.querySelectorAll("[data-close-modal]").forEach((el) => {
      el.addEventListener("click", closeAllModals);
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeAllModals();
    });

    document.getElementById("open-settings-btn").addEventListener("click", openSettingsModal);
    document.getElementById("offline-settings-btn").addEventListener("click", openSettingsModal);
    document.getElementById("health-pill").addEventListener("click", async () => {
      const ok = await checkBackendHealth();
      if (ok && window.location.hash.replace("#", "") === "dashboard") {
        window.DashboardView.refresh();
      }
    });
    document.getElementById("retry-connection-btn").addEventListener("click", async () => {
      const ok = await checkBackendHealth();
      if (ok) {
        const currentView = window.location.hash.replace("#", "") || "dashboard";
        navigateTo(currentView);
      }
    });

    document.getElementById("settings-form").addEventListener("submit", async (event) => {
      event.preventDefault();
      const input = document.getElementById("api-base-url-input");
      AutoFlowAPI.setBaseUrl(input.value);
      closeAllModals();
      AutoFlowAPI.showToast("API base URL updated", "success");
      await checkBackendHealth();
      const currentView = window.location.hash.replace("#", "") || "dashboard";
      navigateTo(currentView);
    });

    document.getElementById("settings-reset-btn").addEventListener("click", () => {
      const resetUrl = AutoFlowAPI.resetBaseUrl();
      document.getElementById("api-base-url-input").value = resetUrl || window.location.origin;
    });

    // Hash routing
    window.addEventListener("hashchange", () => {
      const viewKey = window.location.hash.replace("#", "") || "dashboard";
      navigateTo(viewKey);
    });

    // Boot
    checkBackendHealth();
    const initialView = window.location.hash.replace("#", "") || "dashboard";
    navigateTo(initialView);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
