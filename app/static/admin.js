(() => {
  "use strict";

  const { t, getLang, setLang, applyStaticI18n } = window.MTS_I18N;
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const DEFAULT_THEME = document.documentElement.getAttribute("data-desktop") === "true" ? "light" : "dark";

  const state = {
    theme: localStorage.getItem("mts_theme") || DEFAULT_THEME,
    spotifyConfigured: false,
  };

  function toast(message, type = "ok") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    $("#toast-container").appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function api(url, options = {}) {
    const resp = await fetch(url, { credentials: "same-origin", ...options });
    if (resp.status === 401) {
      window.location.href = "/";
      throw new Error("Unauthorized");
    }
    const ct = resp.headers.get("content-type") || "";
    const data = ct.includes("application/json") ? await resp.json() : await resp.text();
    if (!resp.ok) {
      throw new Error((data && data.detail) || "Request failed");
    }
    return data;
  }

  let topbarMenu = null;

  function syncNativeTitlebar() {
    try {
      if (
        window.pywebview &&
        window.pywebview.api &&
        typeof window.pywebview.api.set_titlebar_theme === "function"
      ) {
        window.pywebview.api.set_titlebar_theme(state.theme);
      }
    } catch (_) {}
  }

  window.addEventListener("pywebviewready", syncNativeTitlebar);

  function applyTheme(theme) {
    state.theme = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", state.theme);
    localStorage.setItem("mts_theme", state.theme);
    if (topbarMenu) topbarMenu.syncLabels();
    syncNativeTitlebar();
  }

  function refreshLanguageUI() {
    applyStaticI18n();
    document.title = t("adminPageTitle");
    if (topbarMenu) topbarMenu.syncLabels();
    $("#spotify-status-badge").textContent = state.spotifyConfigured
      ? t("spotifyConfigured")
      : t("spotifyUnconfigured");
    loadHistory();
  }

  topbarMenu = window.MTS_TOPBAR.initTopbarMenu({
    containerSelector: "#topbar-menu-mount",
    currentPage: "admin",
    getTheme: () => state.theme,
    onToggleTheme: () => applyTheme(state.theme === "dark" ? "light" : "dark"),
    onToggleLang: () => {
      setLang(getLang() === "zh" ? "en" : "zh");
      refreshLanguageUI();
    },
    onLogout: async () => {
      await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
      window.location.href = "/";
    },
    onToast: toast,
  });

  $$(".admin-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      const tab = btn.getAttribute("data-admin-tab");
      $$(".admin-tab").forEach((b) => b.classList.toggle("active", b === btn));
      $$(".admin-panel").forEach((p) => p.classList.toggle("active", p.id === `admin-panel-${tab}`));
      if (tab === "history") loadHistory();
    });
  });

  function actionLabel(act) {
    const map = {
      save: t("actionSave"),
      auto_scrape: t("actionAutoScrape"),
      upload: t("actionUpload"),
      export: t("actionExport"),
    };
    return map[act] || act;
  }

  async function loadHistory() {
    const action = $("#hist-filter-action").value;
    const status = $("#hist-filter-status").value;
    const keyword = $("#hist-filter-kw").value.trim();
    const qs = new URLSearchParams({ action, status, keyword, limit: "250" });
    try {
      const data = await api(`/api/admin/history?${qs.toString()}`);
      const st = data.stats || {};
      $("#stat-total").textContent = String(st.total || 0);
      $("#stat-saved").textContent = String(st.saved || 0);
      $("#stat-scrape-ok").textContent = String(st.scrape_ok || 0);
      $("#stat-scrape-fail").textContent = String(st.scrape_fail || 0);

      const items = data.items || [];
      const tbody = $("#history-tbody");
      if (!items.length) {
        tbody.innerHTML = `<tr><td colspan="6" class="muted" style="text-align:center;padding:28px;">${escapeHtml(t("noHistory"))}</td></tr>`;
        return;
      }
      tbody.innerHTML = items
        .map((row) => {
          const ok = row.status === "success";
          const songLabel = row.track_title
            ? `${row.track_title}${row.track_artist ? ` - ${row.track_artist}` : ""}`
            : row.track_path;
          return `
            <tr>
              <td class="muted">${escapeHtml(row.created_at)}</td>
              <td><span class="mini-tag">${escapeHtml(actionLabel(row.action))}</span></td>
              <td>
                <div style="font-weight:500;">${escapeHtml(songLabel)}</div>
                <div class="muted small">/music/${escapeHtml(row.track_path)}</div>
              </td>
              <td>${escapeHtml(row.source || "-")}</td>
              <td class="muted">${escapeHtml(row.detail || "-")}</td>
              <td><span class="mini-tag ${ok ? "ok" : "err"}">${escapeHtml(ok ? t("statusOk") : t("statusFail"))}</span></td>
            </tr>
          `;
        })
        .join("");
    } catch (err) {
      toast(err.message, "err");
    }
  }

  $("#hist-filter-action").addEventListener("change", loadHistory);
  $("#hist-filter-status").addEventListener("change", loadHistory);
  $("#hist-filter-kw").addEventListener("input", loadHistory);
  $("#btn-hist-refresh").addEventListener("click", loadHistory);
  $("#btn-hist-clear").addEventListener("click", async () => {
    if (!window.confirm(t("toastConfirmClearHist"))) return;
    try {
      await api("/api/admin/history", { method: "DELETE" });
      toast(t("clearHistory"));
      await loadHistory();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  async function loadProfile() {
    const p = await api("/api/admin/profile");
    $("#prof-nickname").value = p.nickname || "";
    $("#prof-email").value = p.email || "";
    $("#prof-bio").value = p.bio || "";
    $("#pwd-username").value = p.username || "";
    $("#sp-client-id").value = p.spotify_client_id || "";
    state.spotifyConfigured = Boolean(p.spotify_configured);
    $("#spotify-status-badge").textContent = state.spotifyConfigured
      ? t("spotifyConfigured")
      : t("spotifyUnconfigured");
  }

  $("#profile-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await api("/api/admin/profile", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          nickname: $("#prof-nickname").value,
          email: $("#prof-email").value,
          bio: $("#prof-bio").value,
        }),
      });
      toast(t("saveProfile"));
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#pwd-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#pwd-error");
    errEl.classList.add("hidden");
    const newPassword = $("#pwd-new").value;
    const confirmPwd = $("#pwd-new-confirm").value;
    if (newPassword.length < 6) {
      errEl.textContent = t("passwordPlaceholder");
      errEl.classList.remove("hidden");
      return;
    }
    if (newPassword !== confirmPwd) {
      errEl.textContent = getLang() === "en" ? "Passwords do not match" : "两次输入的新密码不一致";
      errEl.classList.remove("hidden");
      return;
    }
    try {
      await api("/api/auth/change-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current_password: $("#pwd-current").value,
          new_password: newPassword,
          new_username: $("#pwd-username").value.trim(),
        }),
      });
      $("#pwd-current").value = "";
      $("#pwd-new").value = "";
      $("#pwd-new-confirm").value = "";
      toast(t("updatePassword"));
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });

  $("#spotify-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const p = await api("/api/admin/profile", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          spotify_client_id: $("#sp-client-id").value,
          spotify_client_secret: $("#sp-client-secret").value,
        }),
      });
      state.spotifyConfigured = Boolean(p.spotify_configured);
      $("#spotify-status-badge").textContent = state.spotifyConfigured
        ? t("spotifyConfigured")
        : t("spotifyUnconfigured");
      $("#sp-client-secret").value = "";
      toast(t("saveSpotify"));
    } catch (err) {
      toast(err.message, "err");
    }
  });

  async function init() {
    applyTheme(state.theme);
    applyStaticI18n();
    document.title = t("adminPageTitle");
    const status = await fetch("/api/auth/status", { credentials: "same-origin" }).then((r) => r.json());
    if (status.auth_enabled && (!status.authenticated || status.needs_setup)) {
      window.location.href = "/";
      return;
    }
    if (topbarMenu) {
      topbarMenu.setAuthVisible(status.auth_enabled);
      topbarMenu.syncLabels();
      topbarMenu.checkForUpdates();
    }
    await Promise.all([loadProfile(), loadHistory()]);
  }

  init();
})();
