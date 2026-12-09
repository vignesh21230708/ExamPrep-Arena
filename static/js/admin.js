/* Admin dashboard delete confirmation, PYQ metadata toggle, and cross-tab logout sync */

document.addEventListener("DOMContentLoaded", () => {
  const CHANNEL_NAME = "examprep_admin_auth";
  const LOGOUT_STORAGE_KEY = "examprep_admin_logout";
  const authChannel = typeof BroadcastChannel !== "undefined" ? new BroadcastChannel(CHANNEL_NAME) : null;

  function broadcastAdminLogout() {
    const stamp = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    if (authChannel) {
      try {
        authChannel.postMessage({ type: "ADMIN_LOGOUT", ts: stamp });
      } catch {
        // Ignore channel errors if closed
      }
    }
    try {
      window.localStorage.setItem(LOGOUT_STORAGE_KEY, stamp);
    } catch {
      // Ignore storage errors in restricted contexts
    }
  }

  // Login landing page after logout: notify all other open admin tabs
  const loginPage = document.getElementById("adminLoginPage");
  if (loginPage && loginPage.dataset.loggedOut === "1") {
    broadcastAdminLogout();
    if (window.history && typeof window.history.replaceState === "function") {
      const cleanUrl = window.location.pathname;
      window.history.replaceState({}, document.title, cleanUrl);
    }
  }

  // Protected admin tabs: clear displayed content and redirect when logged out elsewhere
  const protectedRoot = document.getElementById("adminProtectedRoot");
  if (protectedRoot) {
    const loginUrl = protectedRoot.dataset.loginUrl || "/admin/login";
    const sessionCheckUrl = protectedRoot.dataset.sessionCheckUrl || "/admin/api/session";
    let redirecting = false;

    function clearAdminContentAndRedirect() {
      if (redirecting) return;
      redirecting = true;

      const mainEl = document.querySelector("main.main-content");
      if (mainEl) {
        mainEl.innerHTML =
          '<section class="section-block"><div class="container"><div class="panel-card"><p>Admin session ended. Redirecting to login...</p></div></div></section>';
      }
      document.querySelectorAll('a[href^="/admin"]').forEach((link) => {
        if (link.getAttribute("href") !== loginUrl) {
          link.classList.add("is-hidden");
        }
      });
      window.location.replace(loginUrl);
    }

    async function verifyAdminSessionOnServer() {
      if (redirecting) return;
      try {
        const res = await fetch(sessionCheckUrl, {
          method: "GET",
          credentials: "same-origin",
          cache: "no-store",
        });
        if (!res.ok) {
          clearAdminContentAndRedirect();
          return;
        }
        const data = await res.json();
        if (!data || data.authenticated !== true) {
          clearAdminContentAndRedirect();
        }
      } catch {
        // Ignore transient network errors
      }
    }

    if (authChannel) {
      authChannel.addEventListener("message", (event) => {
        if (event.data && event.data.type === "ADMIN_LOGOUT") {
          clearAdminContentAndRedirect();
        }
      });
    }

    window.addEventListener("storage", (event) => {
      if (event.key === LOGOUT_STORAGE_KEY && event.newValue) {
        clearAdminContentAndRedirect();
      }
    });

    window.addEventListener("pageshow", () => {
      verifyAdminSessionOnServer();
    });

    window.addEventListener("focus", () => {
      verifyAdminSessionOnServer();
    });

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) {
        verifyAdminSessionOnServer();
      }
    });
  }

  // Delete question confirmation
  document.querySelectorAll(".delete-question-form").forEach((form) => {
    form.addEventListener("submit", (event) => {
      const confirmed = window.confirm("Delete this question permanently? This cannot be undone.");
      if (!confirmed) {
        event.preventDefault();
      }
    });
  });

  // Toggle PYQ metadata fields
  const categorySelect = document.getElementById("category");
  const pyqBox = document.getElementById("pyqMetadataBox");
  const sourceInput = document.getElementById("source");

  function syncPyqBox() {
    if (!categorySelect || !pyqBox) return;
    const isPyq = categorySelect.value === "pyq";
    pyqBox.classList.toggle("is-hidden", !isPyq);
    if (sourceInput && !sourceInput.dataset.userEdited) {
      if (categorySelect.value === "original") {
        sourceInput.value = "ExamPrep Arena Original Editorial Bank";
      } else if (categorySelect.value === "mock") {
        sourceInput.value = "ExamPrep Arena Mock Test Bank (Original)";
      } else if (categorySelect.value === "pyq" && sourceInput.value.includes("Original")) {
        sourceInput.value = "Independently Rewritten — SSC CHSL Tier-I Public Exam Archive";
      }
    }
  }

  if (sourceInput) {
    sourceInput.addEventListener("input", () => {
      sourceInput.dataset.userEdited = "1";
    });
  }

  if (categorySelect && pyqBox) {
    categorySelect.addEventListener("change", syncPyqBox);
    syncPyqBox();
  }
});
