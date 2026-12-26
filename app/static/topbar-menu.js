(() => {
  "use strict";

  const MENU_SVG = `<svg class="menu-setting-svg" viewBox="0 0 48 48" width="22" height="22" fill="none" stroke="currentColor" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="6" width="36" height="36" rx="9"/><line x1="18" y1="13" x2="18" y2="23.5"/><circle cx="18" cy="28" r="4.5"/><line x1="18" y1="32.5" x2="18" y2="35"/><line x1="30" y1="13" x2="30" y2="15.5"/><circle cx="30" cy="20" r="4.5"/><line x1="30" y1="24.5" x2="30" y2="35"/></svg>`;
  const GITHUB_URL = "https://github.com/CG-Bai/music-tag-studio";

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  /**
   * Mounts the unified icon-only topbar menu + GitHub update check banner/modal
   * consistently across all pages (workspace, /admin, and any future pages).
   */
  function initTopbarMenu({
    containerSelector = "#topbar-menu-mount",
    currentPage = "workspace", // "workspace" | "admin"
    getTheme,
    onToggleTheme,
    onToggleLang,
    onLogout,
    onToast,
  }) {
    const mount = document.querySelector(containerSelector);
    if (!mount) return null;

    const { t } = window.MTS_I18N;
    let authEnabled = false;
    let latestUpdateInfo = null;

    mount.innerHTML = `
      <div class="top-menu-wrap">
        <button id="btn-top-menu" type="button" class="btn btn-secondary menu-icon-btn" aria-label="Menu">
          ${MENU_SVG}
          <span id="menu-update-dot" class="update-dot hidden"></span>
        </button>
        <div id="top-menu-dropdown" class="top-menu-dropdown hidden">
          <button id="btn-toggle-lang" type="button" class="top-menu-item">
            <span data-i18n="menuLangLabel">中英切换</span>
            <span id="menu-lang-val" class="top-menu-val">EN</span>
          </button>
          <button id="btn-toggle-theme" type="button" class="top-menu-item">
            <span data-i18n="menuThemeLabel">外观模式</span>
            <span id="menu-theme-val" class="top-menu-val">浅色模式</span>
          </button>
          ${
            currentPage === "admin"
              ? `<a href="/" class="top-menu-item" data-i18n="backToWorkspace">返回工作台</a>`
              : `<a href="/admin" class="top-menu-item" data-i18n="adminCenter">后台管理</a>`
          }
          <button id="btn-check-update" type="button" class="top-menu-item">
            <span data-i18n="checkUpdate">检查更新</span>
            <span id="menu-version-val" class="top-menu-val">v1.2.0</span>
          </button>
          <a href="${GITHUB_URL}" target="_blank" rel="noopener noreferrer" class="top-menu-item">
            <span data-i18n="aboutGithub">关于</span>
            <span class="top-menu-val">GitHub</span>
          </a>
          <div id="menu-logout-divider" class="top-menu-divider hidden"></div>
          <button id="btn-logout" type="button" class="top-menu-item danger-text hidden" data-i18n="logout">退出登录</button>
        </div>
      </div>
    `;

    // Append Update Notification Banner & Modal once to body
    if (!document.getElementById("update-banner")) {
      const banner = document.createElement("div");
      banner.id = "update-banner";
      banner.className = "update-banner hidden";
      banner.innerHTML = `
        <div class="update-banner-text">
          <span id="update-banner-msg"></span>
        </div>
        <div class="update-banner-actions">
          <button id="btn-update-detail" type="button" class="btn btn-xs btn-primary" data-i18n="updateViewDetail">查看详情</button>
          <button id="btn-update-dismiss" type="button" class="btn btn-xs btn-ghost" data-i18n="updateDismiss">忽略此版本</button>
        </div>
      `;
      document.body.appendChild(banner);
    }

    if (!document.getElementById("update-modal")) {
      const modal = document.createElement("div");
      modal.id = "update-modal";
      modal.className = "overlay hidden";
      modal.innerHTML = `
        <div class="modal-card">
          <div class="modal-header">
            <h3 id="update-modal-title" data-i18n="updateModalTitle">发现新版本</h3>
            <button id="btn-close-update-modal" type="button" class="btn btn-xs btn-ghost" data-i18n="close">关闭</button>
          </div>
          <div class="modal-body" style="display:flex;flex-direction:column;gap:12px;">
            <div class="update-ver-row">
              <span class="pill-badge" id="upd-cur-ver"></span>
              <span class="muted">-&gt;</span>
              <span class="pill-badge update-ver-new" id="upd-new-ver"></span>
            </div>
            <div id="upd-notes-wrap">
              <div class="muted small" style="margin-bottom:4px;" data-i18n="updateNotesLabel">更新说明</div>
              <pre id="upd-notes-text" class="update-notes-pre"></pre>
            </div>
            <div class="update-how-box">
              <div class="muted small" style="margin-bottom:4px;" data-i18n="updateHowTitle">1Panel / Docker 更新方式</div>
              <code class="update-cmd">docker compose pull &amp;&amp; docker compose up -d</code>
            </div>
          </div>
          <div class="modal-footer">
            <button id="btn-update-modal-close" type="button" class="btn btn-ghost" data-i18n="close">关闭</button>
            <a id="btn-update-github" href="${GITHUB_URL}/releases" target="_blank" rel="noopener noreferrer" class="btn btn-primary" data-i18n="updateGoGithub">前往 GitHub 查看</a>
          </div>
        </div>
      `;
      document.body.appendChild(modal);
    }

    const menuBtn = mount.querySelector("#btn-top-menu");
    const dropdown = mount.querySelector("#top-menu-dropdown");
    const langBtn = mount.querySelector("#btn-toggle-lang");
    const themeBtn = mount.querySelector("#btn-toggle-theme");
    const checkUpdBtn = mount.querySelector("#btn-check-update");
    const logoutBtn = mount.querySelector("#btn-logout");
    const logoutDivider = mount.querySelector("#menu-logout-divider");

    function syncLabels() {
      const theme = getTheme ? getTheme() : "dark";
      const themeVal = mount.querySelector("#menu-theme-val");
      const langVal = mount.querySelector("#menu-lang-val");
      const verVal = mount.querySelector("#menu-version-val");
      if (themeVal) themeVal.textContent = theme === "dark" ? t("lightMode") : t("darkMode");
      if (langVal) langVal.textContent = t("langSwitch");
      if (verVal && latestUpdateInfo) {
        verVal.textContent = latestUpdateInfo.has_update
          ? `${t("updateNewBadge")} v${latestUpdateInfo.latest_version}`
          : `v${latestUpdateInfo.current_version}`;
        verVal.classList.toggle("has-new", Boolean(latestUpdateInfo.has_update));
      }
      if (latestUpdateInfo && latestUpdateInfo.has_update) {
        const msgEl = document.getElementById("update-banner-msg");
        if (msgEl) {
          msgEl.textContent = t("updateBannerText", {
            cur: latestUpdateInfo.current_version,
            latest: latestUpdateInfo.latest_version,
          });
        }
      }
    }

    function setAuthVisible(visible) {
      authEnabled = Boolean(visible);
      logoutBtn.classList.toggle("hidden", !authEnabled);
      logoutDivider.classList.toggle("hidden", !authEnabled);
    }

    function openUpdateModal(info) {
      if (!info) return;
      document.getElementById("upd-cur-ver").textContent = `v${info.current_version}`;
      document.getElementById("upd-new-ver").textContent = `v${info.latest_version}`;
      const notes = (info.release_notes || "").trim();
      document.getElementById("upd-notes-text").textContent = notes || t("updateNoNotes");
      document.getElementById("btn-update-github").href = info.release_url || `${GITHUB_URL}/releases`;
      document.getElementById("update-modal").classList.remove("hidden");
    }

    function closeUpdateModal() {
      document.getElementById("update-modal").classList.add("hidden");
    }

    function parseSemver(ver) {
      const nums = String(ver || "")
        .replace(/^[vV]/, "")
        .match(/\d+/g);
      return nums ? nums.slice(0, 4).map(Number) : [0];
    }

    function isNewerVersion(latest, current) {
      const a = parseSemver(latest);
      const b = parseSemver(current);
      const len = Math.max(a.length, b.length);
      for (let i = 0; i < len; i++) {
        const av = a[i] || 0;
        const bv = b[i] || 0;
        if (av > bv) return true;
        if (av < bv) return false;
      }
      return false;
    }

    async function fallbackBrowserGithubCheck(baseInfo) {
      const repoPath = (baseInfo.repo_url || GITHUB_URL).replace(/^https?:\/\/github\.com\//i, "").replace(/\/+$/, "");
      try {
        const relResp = await fetch(`https://api.github.com/repos/${repoPath}/releases/latest`, {
          headers: { Accept: "application/vnd.github+json" },
        });
        if (relResp.ok) {
          const rel = await relResp.json();
          const tag = String(rel.tag_name || "").trim();
          const latest = tag.replace(/^[vV]/, "");
          if (latest) {
            return {
              ...baseInfo,
              latest_version: latest,
              has_update: isNewerVersion(latest, baseInfo.current_version),
              release_name: rel.name || tag,
              release_notes: String(rel.body || "").trim(),
              release_url: rel.html_url || `${GITHUB_URL}/releases`,
              checked: true,
            };
          }
        }
        const tagResp = await fetch(`https://api.github.com/repos/${repoPath}/tags?per_page=5`, {
          headers: { Accept: "application/vnd.github+json" },
        });
        if (tagResp.ok) {
          const tags = await tagResp.json();
          if (Array.isArray(tags) && tags.length) {
            let best = "";
            for (const item of tags) {
              const name = String(item.name || "").trim();
              if (name && (!best || isNewerVersion(name, best))) best = name;
            }
            const latest = best.replace(/^[vV]/, "");
            if (latest) {
              return {
                ...baseInfo,
                latest_version: latest,
                has_update: isNewerVersion(latest, baseInfo.current_version),
                release_name: best,
                release_url: `${GITHUB_URL}/releases/tag/${best}`,
                checked: true,
              };
            }
          }
          return { ...baseInfo, checked: true };
        }
      } catch (_) {}
      return baseInfo;
    }

    async function checkForUpdates({ manual = false } = {}) {
      try {
        const resp = await fetch(`/api/system/update-check${manual ? "?force=true" : ""}`, {
          credentials: "same-origin",
        });
        if (!resp.ok) return;
        let info = await resp.json();
        // If Linux server couldn't reach GitHub, automatically fall back to browser-side CORS check
        if (!info.checked) {
          info = await fallbackBrowserGithubCheck(info);
        }
        latestUpdateInfo = info;

        const dot = mount.querySelector("#menu-update-dot");
        if (dot) dot.classList.toggle("hidden", !info.has_update);
        syncLabels();

        const dismissed = localStorage.getItem("mts_dismissed_version") || "";
        const banner = document.getElementById("update-banner");
        if (info.has_update) {
          if (manual) {
            openUpdateModal(info);
          } else if (dismissed !== info.latest_version) {
            banner.classList.remove("hidden");
          }
        } else {
          banner.classList.add("hidden");
          if (manual && onToast) {
            onToast(
              info.checked
                ? t("updateUpToDate", { v: info.current_version })
                : t("updateCheckFailed"),
              info.checked ? "ok" : "err"
            );
          }
        }
      } catch (_) {
        if (manual && onToast) onToast(t("updateCheckFailed"), "err");
      }
    }

    menuBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      dropdown.classList.toggle("hidden");
    });

    document.addEventListener("click", (e) => {
      if (!e.target.closest(".top-menu-wrap")) {
        dropdown.classList.add("hidden");
      }
    });

    langBtn.addEventListener("click", () => {
      dropdown.classList.add("hidden");
      if (onToggleLang) onToggleLang();
      syncLabels();
    });

    themeBtn.addEventListener("click", () => {
      dropdown.classList.add("hidden");
      if (onToggleTheme) onToggleTheme();
      syncLabels();
    });

    checkUpdBtn.addEventListener("click", () => {
      dropdown.classList.add("hidden");
      checkForUpdates({ manual: true });
    });

    logoutBtn.addEventListener("click", () => {
      dropdown.classList.add("hidden");
      if (onLogout) onLogout();
    });

    document.getElementById("btn-update-detail").addEventListener("click", () => {
      openUpdateModal(latestUpdateInfo);
    });

    document.getElementById("btn-update-dismiss").addEventListener("click", () => {
      if (latestUpdateInfo && latestUpdateInfo.latest_version) {
        localStorage.setItem("mts_dismissed_version", latestUpdateInfo.latest_version);
      }
      document.getElementById("update-banner").classList.add("hidden");
    });

    document.getElementById("btn-close-update-modal").addEventListener("click", closeUpdateModal);
    document.getElementById("btn-update-modal-close").addEventListener("click", closeUpdateModal);

    // In desktop pywebview mode, open external target="_blank" links in the real system browser
    document.addEventListener("click", (e) => {
      const link = e.target.closest('a[target="_blank"]');
      if (!link) return;
      const href = link.getAttribute("href") || "";
      if (
        href.startsWith("http") &&
        window.pywebview &&
        window.pywebview.api &&
        typeof window.pywebview.api.open_external === "function"
      ) {
        e.preventDefault();
        window.pywebview.api.open_external(href);
      }
    });

    syncLabels();

    return {
      syncLabels,
      setAuthVisible,
      checkForUpdates,
    };
  }

  window.MTS_TOPBAR = { initTopbarMenu, escapeHtml };
})();
