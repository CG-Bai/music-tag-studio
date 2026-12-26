(() => {
  "use strict";

  const { t, getLang, setLang, applyStaticI18n } = window.MTS_I18N;

  const ALL_SOURCES = [
    { key: "kugou", zh: "酷狗音乐", en: "KuGou", tagZh: "标签/封面/歌词", tagEn: "Tags/Cover/LRC" },
    { key: "qq", zh: "QQ音乐", en: "QQ Music", tagZh: "标签/封面/歌词", tagEn: "Tags/Cover/LRC" },
    { key: "netease", zh: "网易云音乐", en: "NetEase", tagZh: "标签/封面/歌词", tagEn: "Tags/Cover/LRC" },
    { key: "kuwo", zh: "酷我音乐", en: "KuWo", tagZh: "标签/封面/歌词", tagEn: "Tags/Cover/LRC" },
    { key: "migu", zh: "咪咕音乐", en: "MiGu", tagZh: "标签/封面/歌词", tagEn: "Tags/Cover/LRC" },
    { key: "itunes", zh: "iTunes", en: "iTunes", tagZh: "高清封面/标签", tagEn: "HD Cover/Tags" },
    { key: "deezer", zh: "Deezer", en: "Deezer", tagZh: "欧美/高清封面", tagEn: "Global/HD Cover" },
    { key: "lrclib", zh: "LRCLIB", en: "LRCLIB", tagZh: "同步歌词库", tagEn: "Synced Lyrics" },
    { key: "musicbrainz", zh: "MusicBrainz", en: "MusicBrainz", tagZh: "开源元数据", tagEn: "Open Metadata" },
    { key: "spotify", zh: "Spotify", en: "Spotify", tagZh: "需后台配置密钥", tagEn: "Needs API Keys" },
  ];

  const DEFAULT_SOURCES = ["kugou", "qq", "netease", "kuwo", "migu", "itunes", "deezer", "lrclib"];
  const CN_SOURCES = ["kugou", "qq", "netease", "kuwo", "migu"];

  const DEFAULT_THEME = document.documentElement.getAttribute("data-desktop") === "true" ? "light" : "dark";

  const state = {
    theme: localStorage.getItem("mts_theme") || DEFAULT_THEME,
    viewMode: localStorage.getItem("mts_view_mode") || "list",
    sortField: localStorage.getItem("mts_sort_field") || "filename",
    sortDir: localStorage.getItem("mts_sort_dir") === "desc" ? "desc" : "asc",
    leftScope: "server", // "server" | "temp"
    tempCount: 0,
    desktopMode: false,
    desktopRootDir: "",
    desktopLoaded: false,
    authEnabled: false,
    needsSetup: false,
    authenticated: false,
    username: "",
    nickname: "",
    spotifyConfigured: false,
    currentDir: "",
    parentDir: null,
    breadcrumbs: [],
    folders: [],
    tracks: [],
    includeSubdirs: false,
    selectedPaths: new Set(),
    activePath: null,
    pendingCoverUrl: null,
    pendingCoverBase64: null,
    clearCoverFlag: false,
    selectedSources: new Set(loadSavedSources()),
    lastSearchResults: { combined: [], metadata: [], covers: [], lyrics: [] },
  };

  function loadSavedSources() {
    try {
      const raw = localStorage.getItem("mts_sources");
      if (raw) {
        const parsed = JSON.parse(raw);
        if (Array.isArray(parsed) && parsed.length) return parsed;
      }
    } catch (_) {}
    return DEFAULT_SOURCES;
  }

  function saveSources() {
    localStorage.setItem("mts_sources", JSON.stringify(Array.from(state.selectedSources)));
  }

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  // ---------------------------------------------------------------------------
  // URL Path <-> Directory Sync (Supports Browser Back/Forward Mouse Buttons!)
  // ---------------------------------------------------------------------------

  function getDirFromUrl() {
    const raw = (window.location.pathname || "/").replace(/^\/+|\/+$/g, "");
    if (!raw || raw === "admin") return "";
    return raw
      .split("/")
      .map((seg) => {
        try {
          return decodeURIComponent(seg);
        } catch (_) {
          return seg;
        }
      })
      .join("/");
  }

  function buildDirUrl(dir) {
    const cleaned = (dir || "").replace(/^\/+|\/+$/g, "");
    if (!cleaned) return "/";
    return (
      "/" +
      cleaned
        .split("/")
        .map((seg) => encodeURIComponent(seg))
        .join("/")
    );
  }

  window.addEventListener("popstate", (e) => {
    if (!state.authenticated && state.authEnabled) return;
    if (state.desktopMode) {
      if (!state.desktopLoaded) return;
      const targetDir = e.state && typeof e.state.dir === "string" ? e.state.dir : "";
      loadServerDirectory(targetDir, { pushUrl: false });
      return;
    }
    const targetDir = getDirFromUrl();
    loadServerDirectory(targetDir, { pushUrl: false });
  });

  // ---------------------------------------------------------------------------
  // Utilities & API Wrapper
  // ---------------------------------------------------------------------------

  function toast(message, type = "ok") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    $("#toast-container").appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  function formatSize(bytes) {
    if (!bytes) return "0 B";
    const units = ["B", "KB", "MB", "GB"];
    let i = 0;
    let val = bytes;
    while (val >= 1024 && i < units.length - 1) {
      val /= 1024;
      i++;
    }
    return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  function formatDuration(sec) {
    if (!sec || sec <= 0) return "--:--";
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function api(url, options = {}) {
    const resp = await fetch(url, {
      credentials: "same-origin",
      ...options,
    });
    if (resp.status === 401) {
      showLogin();
      throw new Error(getLang() === "en" ? "Please sign in" : "未登录或会话已过期");
    }
    const contentType = resp.headers.get("content-type") || "";
    const data = contentType.includes("application/json")
      ? await resp.json()
      : await resp.text();
    if (!resp.ok) {
      const msg = (data && data.detail) || (typeof data === "string" ? data : "Request failed");
      throw new Error(msg);
    }
    return data;
  }

  // ---------------------------------------------------------------------------
  // Topbar Merged Menu, Theme & Language Switching
  // ---------------------------------------------------------------------------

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
    document.title = t("appTitle");
    if (topbarMenu) topbarMenu.syncLabels();
    applyDesktopModeUI();
    updateSortUI();
    syncAudioPlayerUI();
    refreshLiveLyricsFromEditor();
    updateGreeting();
    renderBreadcrumb();
    renderLeftPane();
    renderSourceDropdown();
    renderSearchResults(state.lastSearchResults);
    if (!$("#batch-modal").classList.contains("hidden")) {
      renderBatchStudio();
    }
  }

  topbarMenu = window.MTS_TOPBAR.initTopbarMenu({
    containerSelector: "#topbar-menu-mount",
    currentPage: "workspace",
    getTheme: () => state.theme,
    onToggleTheme: () => applyTheme(state.theme === "dark" ? "light" : "dark"),
    onToggleLang: () => {
      setLang(getLang() === "zh" ? "en" : "zh");
      refreshLanguageUI();
    },
    onLogout: async () => {
      await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
      state.authenticated = false;
      showLogin();
    },
    onToast: toast,
  });

  // ---------------------------------------------------------------------------
  // Pane Horizontal Resizers & Lyrics Bottom Vertical Resizer
  // ---------------------------------------------------------------------------

  function initResizers() {
    const leftPane = $("#pane-left");
    const rightPane = $("#pane-right");

    const savedLeft = Number(localStorage.getItem("mts_left_w"));
    const savedRight = Number(localStorage.getItem("mts_right_w"));
    if (savedLeft >= 240 && savedLeft <= 680) leftPane.style.width = `${savedLeft}px`;
    if (savedRight >= 260 && savedRight <= 680) rightPane.style.width = `${savedRight}px`;

    function bindHorizontalResizer(handleEl, targetPane, side) {
      handleEl.addEventListener("mousedown", (e) => {
        e.preventDefault();
        const startX = e.clientX;
        const startW = targetPane.getBoundingClientRect().width;
        handleEl.classList.add("active");
        document.body.classList.add("is-resizing");

        function onMove(ev) {
          const dx = ev.clientX - startX;
          const nextW = side === "left" ? startW + dx : startW - dx;
          const clamped = Math.max(240, Math.min(680, Math.round(nextW)));
          targetPane.style.width = `${clamped}px`;
        }

        function onUp() {
          handleEl.classList.remove("active");
          document.body.classList.remove("is-resizing");
          localStorage.setItem(
            side === "left" ? "mts_left_w" : "mts_right_w",
            String(Math.round(targetPane.getBoundingClientRect().width))
          );
          window.removeEventListener("mousemove", onMove);
          window.removeEventListener("mouseup", onUp);
        }

        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
      });
    }

    bindHorizontalResizer($("#resizer-left"), leftPane, "left");
    bindHorizontalResizer($("#resizer-right"), rightPane, "right");

    const lyricsArea = $("#field-lyrics");
    const lyricsHandle = $("#lyrics-resize-handle");

    lyricsHandle.addEventListener("mousedown", (e) => {
      e.preventDefault();
      const startY = e.clientY;
      const startH = lyricsArea.getBoundingClientRect().height;
      lyricsHandle.classList.add("active");
      document.body.classList.add("is-resizing");

      function onMove(ev) {
        const nextH = Math.max(110, Math.min(760, Math.round(startH + (ev.clientY - startY))));
        lyricsArea.style.flex = "0 0 auto";
        lyricsArea.style.height = `${nextH}px`;
      }

      function onUp() {
        lyricsHandle.classList.remove("active");
        document.body.classList.remove("is-resizing");
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      }

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });

    // Middle vertical splitter between Top Editor Card and Bottom Synced Lyrics Player Card
    const midResizer = $("#resizer-middle-v");
    const stageEl = $("#live-lyrics-stage");
    const savedStageH = Number(localStorage.getItem("mts_live_stage_h"));
    if (savedStageH >= 56 && savedStageH <= 420) {
      stageEl.style.height = `${savedStageH}px`;
    }

    midResizer.addEventListener("mousedown", (e) => {
      e.preventDefault();
      if (liveLrcHidden) {
        liveLrcHidden = false;
        localStorage.setItem("mts_live_lrc_hidden", "0");
        syncLiveLyricsToggleUI();
      }
      const startY = e.clientY;
      const startH = stageEl.getBoundingClientRect().height;
      midResizer.classList.add("active");
      document.body.classList.add("is-resizing");

      function onMove(ev) {
        // Dragging splitter UP increases bottom player lyrics height; dragging DOWN decreases it
        const nextH = Math.max(56, Math.min(420, Math.round(startH + (startY - ev.clientY))));
        stageEl.style.height = `${nextH}px`;
      }

      function onUp() {
        midResizer.classList.remove("active");
        document.body.classList.remove("is-resizing");
        localStorage.setItem("mts_live_stage_h", String(Math.round(stageEl.getBoundingClientRect().height)));
        updateActiveLiveLyric(audioEl.currentTime || 0, true);
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      }

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });
  }

  // ---------------------------------------------------------------------------
  // Authentication & First-Time Setup
  // ---------------------------------------------------------------------------

  function updateGreeting() {
    const badge = $("#user-greeting");
    if (state.desktopMode) {
      badge.classList.add("hidden");
      return;
    }
    badge.classList.remove("hidden");
    const label = state.nickname || state.username;
    badge.textContent = label ? `${t("currentUserPrefix")}${label}` : "Docker / 1Panel";
  }

  function applyDesktopModeUI() {
    const isDesk = state.desktopMode;
    $("#user-greeting").classList.toggle("hidden", isDesk);
    $("#btn-desktop-pick-folder").classList.toggle("hidden", !isDesk);
    $("#btn-desktop-pick-files").classList.toggle("hidden", !isDesk);
    $("#btn-desktop-clear").classList.toggle("hidden", !isDesk);
    $("#lbl-web-upload").classList.toggle("hidden", isDesk);
    $("#left-scope-switch").classList.toggle("hidden", isDesk);
    $("#desktop-pane-title").classList.toggle("hidden", !isDesk);
    $("#btn-download-track").classList.toggle("hidden", isDesk);
    $("#btn-reveal-explorer").classList.toggle("hidden", !isDesk);
    $("#btn-export-track").classList.toggle("hidden", isDesk);
    const tempDescEl = $("#temp-nav-wrap .muted");
    if (tempDescEl) {
      tempDescEl.textContent = isDesk ? t("desktopOpenedDesc") : t("tempAreaDesc");
    }
    const clearTempBtn = $("#btn-temp-clear");
    if (clearTempBtn) {
      clearTempBtn.textContent = isDesk ? t("desktopClearList") : t("clearTemp");
    }
    const dropSubEl = $("#global-drop-overlay .muted");
    if (dropSubEl) {
      dropSubEl.textContent = isDesk ? t("desktopDropOverlaySub") : t("dropOverlaySub");
    }
    updateScopeUI();
    updateGreeting();
  }

  function showLogin() {
    const isSetup = state.needsSetup;
    $("#auth-title").textContent = isSetup ? t("setupTitle") : "MusicTag Studio";
    $("#auth-subtitle").textContent = isSetup ? t("setupSubtitle") : t("loginSubtitle");
    $("#btn-auth-submit").textContent = isSetup ? t("setupSubmit") : t("loginSubmit");
    $("#login-confirm-wrap").classList.toggle("hidden", !isSetup);
    $("#login-password-confirm").required = isSetup;
    $("#setup-hint").classList.toggle("hidden", !isSetup);
    $("#login-error").classList.add("hidden");
    $("#login-password").value = "";
    $("#login-password-confirm").value = "";
    $("#login-overlay").classList.remove("hidden");
    setTimeout(() => $("#login-username").focus(), 50);
  }

  function hideLogin() {
    $("#login-overlay").classList.add("hidden");
  }

  async function checkAuth() {
    const info = await fetch("/api/auth/status", { credentials: "same-origin" }).then((r) => r.json());
    state.desktopMode = Boolean(info.desktop_mode);
    state.desktopRootDir = info.music_dir || "";
    state.authEnabled = Boolean(info.auth_enabled);
    state.needsSetup = Boolean(info.needs_setup);
    state.authenticated = Boolean(info.authenticated);
    state.username = info.username || "";
    state.nickname = info.nickname || "";
    state.spotifyConfigured = Boolean(info.spotify_configured);
    applyDesktopModeUI();
    renderSourceDropdown();
    if (topbarMenu) topbarMenu.setAuthVisible(state.authEnabled);
    if (state.authEnabled && (state.needsSetup || !state.authenticated)) {
      showLogin();
    } else {
      hideLogin();
      if (state.desktopMode) {
        // Windows Desktop starts clean & empty until user picks a folder or files
        state.desktopLoaded = false;
        state.folders = [];
        state.tracks = [];
        updateScopeUI();
        renderLeftPane();
      } else {
        const initialDir = getDirFromUrl();
        await Promise.all([
          loadServerDirectory(initialDir, { pushUrl: false }),
          refreshTempCount(),
        ]);
      }
      if (topbarMenu) topbarMenu.checkForUpdates();
    }
  }

  $("#login-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#login-error");
    errEl.classList.add("hidden");
    const username = $("#login-username").value.trim();
    const password = $("#login-password").value;

    if (state.needsSetup) {
      const confirmPwd = $("#login-password-confirm").value;
      if (password.length < 6) {
        errEl.textContent = t("passwordPlaceholder");
        errEl.classList.remove("hidden");
        return;
      }
      if (password !== confirmPwd) {
        errEl.textContent = getLang() === "en" ? "Passwords do not match" : "两次输入的密码不一致";
        errEl.classList.remove("hidden");
        return;
      }
      try {
        const res = await api("/api/auth/setup", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ username, password }),
        });
        state.needsSetup = false;
        state.authenticated = true;
        state.username = res.username || username;
        updateGreeting();
        hideLogin();
        toast(getLang() === "en" ? "Admin account created" : "管理员账号注册成功");
        await loadServerDirectory(getDirFromUrl(), { pushUrl: false });
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
      }
      return;
    }

    try {
      const res = await api("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      state.authenticated = true;
      state.username = res.username || username;
      await checkAuth();
      toast(getLang() === "en" ? "Signed in" : "登录成功");
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  });

  $("#brand-home-link").addEventListener("click", (e) => {
    e.preventDefault();
    if (state.desktopMode && !state.desktopLoaded) return;
    loadServerDirectory("", { pushUrl: true });
  });

  // ---------------------------------------------------------------------------
  // Left Pane: Server Directory / Temp Local Staging + 3 View Modes
  // ---------------------------------------------------------------------------

  const FOLDER_SVG = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>`;

  function updateScopeUI() {
    const isTemp = state.leftScope === "temp";
    $("#btn-scope-server").classList.toggle("active", !isTemp);
    $("#btn-scope-temp").classList.toggle("active", isTemp);
    if (state.desktopMode) {
      // Desktop mode: hide directory nav bar until a folder is actually opened
      $("#server-nav-wrap").classList.toggle("hidden", isTemp || !state.desktopLoaded);
      $("#temp-nav-wrap").classList.toggle("hidden", !isTemp || !state.tracks.length);
      $("#lbl-include-sub").classList.toggle("hidden", isTemp || !state.desktopLoaded);
    } else {
      $("#server-nav-wrap").classList.toggle("hidden", isTemp);
      $("#temp-nav-wrap").classList.toggle("hidden", !isTemp);
      $("#lbl-include-sub").classList.toggle("hidden", isTemp);
    }
    $("#temp-count-badge").textContent = String(state.tempCount);
  }

  async function refreshTempCount() {
    try {
      const endpoint = state.desktopMode ? "/api/desktop/opened-files" : "/api/temp/list";
      const data = await api(endpoint);
      state.tempCount = data.total || 0;
      $("#temp-count-badge").textContent = String(state.tempCount);
      return data.tracks || [];
    } catch (_) {
      return [];
    }
  }

  async function loadTempTracks() {
    state.leftScope = "temp";
    updateScopeUI();
    const contentEl = $("#dir-content");
    contentEl.innerHTML = `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("loadingDir"))}</p></div>`;
    try {
      const tracks = await refreshTempCount();
      state.folders = [];
      state.tracks = tracks;
      const validPaths = new Set(tracks.map((x) => x.path));
      for (const p of Array.from(state.selectedPaths)) {
        if (!validPaths.has(p)) state.selectedPaths.delete(p);
      }
      renderLeftPane();
    } catch (err) {
      contentEl.innerHTML = `<div class="empty-state small-empty"><p class="error-text">${escapeHtml(err.message)}</p></div>`;
    }
  }

  $("#btn-scope-server").addEventListener("click", () => {
    state.leftScope = "server";
    updateScopeUI();
    loadServerDirectory(state.currentDir, { pushUrl: false });
  });

  $("#btn-scope-temp").addEventListener("click", () => {
    loadTempTracks();
  });

  $("#btn-temp-clear").addEventListener("click", async () => {
    try {
      await api(state.desktopMode ? "/api/desktop/opened-files" : "/api/temp/clear", { method: "DELETE" });
      state.tempCount = 0;
      if (state.activePath && (state.activePath.startsWith("__temp__/") || state.activePath.startsWith("__local__/"))) {
        state.activePath = null;
        renderEditor(null);
      }
      toast(t("clearTemp"));
      await loadTempTracks();
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Native Windows Desktop Folder / File Picker & Direct Drag-and-Drop
  async function openDesktopPaths(paths) {
    if (!paths || !paths.length) return;
    try {
      const data = await api("/api/desktop/open-files", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths }),
      });
      const addedFolders = data.added_folders || 0;
      const addedFiles = data.added_files || 0;
      if (!addedFolders && !addedFiles) {
        toast(getLang() === "en" ? "No supported audio files or folders found" : "未找到支持的音频文件或文件夹", "err");
        return;
      }
      state.desktopLoaded = true;
      state.leftScope = "server";
      updateScopeUI();
      await loadServerDirectory(data.open_dir || "", { pushUrl: true });
      if (data.first_track_path) {
        selectTrack(data.first_track_path);
      }
      if (getLang() === "en") {
        const parts = [];
        if (addedFolders) parts.push(`${addedFolders} folder(s)`);
        if (addedFiles) parts.push(`${addedFiles} file(s)`);
        toast(`Imported ${parts.join(" & ")}`);
      } else {
        const parts = [];
        if (addedFolders) parts.push(`${addedFolders} 个文件夹`);
        if (addedFiles) parts.push(`${addedFiles} 首本地歌曲`);
        toast(`已导入 ${parts.join("、")}`);
      }
    } catch (err) {
      toast(err.message, "err");
    }
  }

  $("#btn-desktop-pick-folder").addEventListener("click", async () => {
    if (!window.pywebview || !window.pywebview.api) return;
    try {
      const res = await window.pywebview.api.pick_folder();
      if (res && res.ok && res.path) {
        await openDesktopPaths([res.path]);
      }
    } catch (err) {
      toast(err.message || String(err), "err");
    }
  });

  $("#btn-desktop-clear").addEventListener("click", async () => {
    try {
      await api("/api/desktop/workspace", { method: "DELETE" });
      state.desktopLoaded = false;
      state.currentDir = "";
      state.parentDir = null;
      state.breadcrumbs = [];
      state.folders = [];
      state.tracks = [];
      state.selectedPaths.clear();
      if (state.activePath) {
        state.activePath = null;
        renderEditor(null);
      }
      updateScopeUI();
      renderLeftPane();
      toast(t("desktopClearedToast"));
    } catch (err) {
      toast(err.message, "err");
    }
  });

  $("#btn-reveal-explorer").addEventListener("click", () => {
    if (!state.activePath || !window.pywebview || !window.pywebview.api) return;
    window.pywebview.api.reveal_in_explorer(state.activePath);
  });

  $("#btn-desktop-pick-files").addEventListener("click", async () => {
    if (!window.pywebview || !window.pywebview.api) return;
    try {
      const res = await window.pywebview.api.pick_files();
      if (res && res.ok && res.paths && res.paths.length) {
        await openDesktopPaths(res.paths);
      }
    } catch (err) {
      toast(err.message || String(err), "err");
    }
  });

  window.addEventListener("mts-desktop-files-dropped", (e) => {
    const paths = (e.detail && e.detail.paths) || [];
    if (paths.length) {
      dropOverlay.classList.add("hidden");
      windowDragDepth = 0;
      openDesktopPaths(paths);
    }
  });

  function applyViewMode(mode) {
    state.viewMode = ["list", "grid", "filename"].includes(mode) ? mode : "list";
    localStorage.setItem("mts_view_mode", state.viewMode);
    $$(".view-btn").forEach((b) => {
      b.classList.toggle("active", b.getAttribute("data-view") === state.viewMode);
    });
    renderLeftPane();
  }

  $$(".view-btn").forEach((b) => {
    b.addEventListener("click", () => applyViewMode(b.getAttribute("data-view")));
  });

  async function loadServerDirectory(path = "", { pushUrl = true } = {}) {
    state.leftScope = "server";
    updateScopeUI();
    const contentEl = $("#dir-content");
    contentEl.innerHTML = `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("loadingDir"))}</p></div>`;
    try {
      const data = await api(`/api/fs/list?path=${encodeURIComponent(path)}&with_meta=true`);
      state.currentDir = data.path || "";
      state.parentDir = data.parent;
      state.breadcrumbs = data.breadcrumbs || [];
      state.folders = data.folders || [];

      if (pushUrl) {
        if (state.desktopMode) {
          window.history.pushState({ dir: state.currentDir }, "", "/");
        } else {
          const targetUrl = buildDirUrl(state.currentDir);
          if (window.location.pathname !== targetUrl) {
            window.history.pushState({ dir: state.currentDir }, "", targetUrl);
          }
        }
      }

      if (state.includeSubdirs) {
        const scan = await api(
          `/api/fs/scan-folder?path=${encodeURIComponent(state.currentDir)}&recursive=true`
        );
        state.tracks = scan.tracks || [];
      } else {
        state.tracks = data.files || [];
      }

      const validPaths = new Set(state.tracks.map((tItem) => tItem.path));
      for (const p of Array.from(state.selectedPaths)) {
        if (!validPaths.has(p)) state.selectedPaths.delete(p);
      }

      renderBreadcrumb();
      renderLeftPane();
    } catch (err) {
      // If deep URL folder no longer exists, fall back cleanly to root
      if (path && !pushUrl) {
        window.history.replaceState({ dir: "" }, "", "/");
        await loadServerDirectory("", { pushUrl: false });
        return;
      }
      contentEl.innerHTML = `<div class="empty-state small-empty"><p class="error-text">${escapeHtml(err.message)}</p></div>`;
    }
  }

  function renderBreadcrumb() {
    $("#btn-dir-up").disabled = state.parentDir === null;
    const bc = $("#dir-breadcrumb");
    if (state.desktopMode) {
      let html = `<button type="button" class="crumb-btn" data-crumb="">${escapeHtml(t("desktopRootLabel"))}</button>`;
      for (const item of state.breadcrumbs || []) {
        html += `<span class="crumb-sep">/</span><button type="button" class="crumb-btn" data-crumb="${escapeHtml(item.path)}">${escapeHtml(item.label)}</button>`;
      }
      bc.innerHTML = html;
      return;
    }
    const rootLabel = t("rootDir");
    const parts = state.currentDir ? state.currentDir.split("/").filter(Boolean) : [];
    let html = `<button type="button" class="crumb-btn" data-crumb="">${escapeHtml(rootLabel)}</button>`;
    let acc = "";
    for (const part of parts) {
      acc = acc ? `${acc}/${part}` : part;
      html += `<span class="crumb-sep">/</span><button type="button" class="crumb-btn" data-crumb="${escapeHtml(acc)}">${escapeHtml(part)}</button>`;
    }
    bc.innerHTML = html;
  }

  $("#dir-breadcrumb").addEventListener("click", (e) => {
    const btn = e.target.closest("[data-crumb]");
    if (btn) loadServerDirectory(btn.getAttribute("data-crumb"), { pushUrl: true });
  });

  $("#btn-dir-up").addEventListener("click", () => {
    if (state.parentDir !== null) loadServerDirectory(state.parentDir, { pushUrl: true });
  });
  $("#btn-dir-root").addEventListener("click", () => loadServerDirectory("", { pushUrl: true }));
  $("#btn-dir-refresh").addEventListener("click", () => loadServerDirectory(state.currentDir, { pushUrl: false }));

  $("#chk-include-sub").addEventListener("change", (e) => {
    state.includeSubdirs = e.target.checked;
    loadServerDirectory(state.currentDir, { pushUrl: false });
  });

  const collator = new Intl.Collator("zh-CN", { numeric: true, sensitivity: "base" });

  function updateSortUI() {
    $("#sort-field").value = state.sortField;
    $("#btn-sort-dir").textContent = state.sortDir === "desc" ? t("sortDesc") : t("sortAsc");
  }

  $("#sort-field").addEventListener("change", (e) => {
    state.sortField = e.target.value;
    localStorage.setItem("mts_sort_field", state.sortField);
    renderLeftPane();
  });

  $("#btn-sort-dir").addEventListener("click", () => {
    state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
    localStorage.setItem("mts_sort_dir", state.sortDir);
    updateSortUI();
    renderLeftPane();
  });

  function sortTrackList(list) {
    const field = state.sortField || "filename";
    const factor = state.sortDir === "desc" ? -1 : 1;
    const numericFields = new Set(["duration", "mtime", "size"]);

    return list.slice().sort((a, b) => {
      if (numericFields.has(field)) {
        const na = Number(a[field] || 0);
        const nb = Number(b[field] || 0);
        if (na !== nb) return (na - nb) * factor;
      } else {
        const va =
          field === "filename"
            ? String(a.filename || a.name || "")
            : field === "title"
            ? String(a.title || a.filename || a.name || "")
            : String(a[field] || "");
        const vb =
          field === "filename"
            ? String(b.filename || b.name || "")
            : field === "title"
            ? String(b.title || b.filename || b.name || "")
            : String(b[field] || "");
        const cmp = collator.compare(va, vb);
        if (cmp !== 0) return cmp * factor;
      }
      return collator.compare(String(a.filename || a.name || ""), String(b.filename || b.name || "")) * factor;
    });
  }

  function getVisibleTracks() {
    const filter = ($("#queue-filter").value || "").trim().toLowerCase();
    const filtered = !filter
      ? state.tracks
      : state.tracks.filter((item) => {
          const hay = `${item.filename || item.name} ${item.title} ${item.artist} ${item.album} ${item.path}`.toLowerCase();
          return hay.includes(filter);
        });
    return sortTrackList(filtered);
  }

  function getVisibleFolders() {
    const filter = ($("#queue-filter").value || "").trim().toLowerCase();
    if (!filter) return state.folders;
    return state.folders.filter((f) => f.name.toLowerCase().includes(filter));
  }

  function updateSelectionSummary() {
    const total = state.tracks.length;
    const sel = state.selectedPaths.size;
    $("#dir-summary").textContent = t("songsCount", { n: total });
    $("#selected-summary").textContent = t("selectedCount", { n: sel });
    $("#btn-batch-scrape").disabled = total === 0;
  }

  function renderLeftPane() {
    const contentEl = $("#dir-content");
    const folders = getVisibleFolders();
    const tracks = getVisibleTracks();
    updateSelectionSummary();

    if (!folders.length && !tracks.length) {
      let emptyTitle;
      let emptyDesc;
      if (state.desktopMode && !state.desktopLoaded) {
        emptyTitle = t("desktopStartEmptyTitle");
        emptyDesc = t("desktopStartEmptyDesc");
      } else if (state.leftScope === "temp") {
        emptyTitle = state.desktopMode ? t("desktopOpenedEmptyTitle") : t("tempEmptyTitle");
        emptyDesc = state.desktopMode ? t("desktopOpenedEmptyDesc") : t("tempEmptyDesc");
      } else {
        emptyTitle = t("emptyDirTitle");
        emptyDesc = t("emptyDirDesc");
      }
      contentEl.innerHTML = `<div class="empty-state small-empty">
        <p>${escapeHtml(emptyTitle)}</p>
        <p class="muted small">${escapeHtml(emptyDesc)}</p>
      </div>`;
      return;
    }

    let html = "";
    if (folders.length) {
      html += `<div class="dir-section-label">${escapeHtml(t("foldersLabel", { n: folders.length }))}</div>`;
      html += folders
        .map(
          (f) => `
          <div class="folder-row" data-open-dir="${escapeHtml(f.path)}" title="${escapeHtml(f.display_path || f.name)}">
            <span class="folder-icon-box">${FOLDER_SVG}</span>
            <span class="folder-name">${escapeHtml(f.name)}</span>
            <span class="count-chip">${f.item_count ?? 0}</span>
            ${f.removable ? `<button type="button" class="folder-remove-btn" data-remove-desktop="${escapeHtml(f.path)}">${escapeHtml(t("removeTempItem"))}</button>` : ""}
          </div>
        `
        )
        .join("");
    }

    if (tracks.length) {
      html += `<div class="dir-section-label">${escapeHtml(t("filesLabel", { n: tracks.length }))}</div>`;
      const modeClass =
        state.viewMode === "grid"
          ? "grid-mode"
          : state.viewMode === "filename"
          ? "filename-mode"
          : "list-mode";
      html += `<div class="tracks-container ${modeClass}">`;
      html += tracks
        .map((item, idx) => {
          const isActive = item.path === state.activePath;
          const isSelected = state.selectedPaths.has(item.path);
          const rawFilename = item.filename || item.name || item.path;

          const removeBtnHtml = item.removable
            ? `<button type="button" class="track-temp-del" data-remove-desktop="${escapeHtml(item.path)}">${escapeHtml(t("removeTempItem"))}</button>`
            : state.leftScope === "temp"
            ? `<button type="button" class="track-temp-del" data-del-temp="${escapeHtml(item.path)}">${escapeHtml(t("removeTempItem"))}</button>`
            : "";

          if (state.viewMode === "filename") {
            return `
              <div class="track-item ${isActive ? "active" : ""} ${isSelected ? "selected" : ""}" data-path="${escapeHtml(item.path)}" data-idx="${idx}" title="${escapeHtml(rawFilename)}">
                <div class="track-select-zone" data-select-path="${escapeHtml(item.path)}" data-select-idx="${idx}" title="${escapeHtml(t("selectZoneTip"))}">
                  <input type="checkbox" ${isSelected ? "checked" : ""} tabindex="-1" />
                </div>
                <div class="track-row-main" data-open-track="${escapeHtml(item.path)}">
                  <span class="track-filename-only">${escapeHtml(rawFilename)}</span>
                </div>
                ${removeBtnHtml}
              </div>
            `;
          }

          const displayTitle = item.title || rawFilename;
          const displaySub = [item.artist || t("unknownArtist"), item.album || ""].filter(Boolean).join(" · ");
          const coverHtml = item.has_cover
            ? `<img src="/api/tracks/cover?path=${encodeURIComponent(item.path)}&m=${item.mtime || 0}" loading="lazy" alt="" onerror="this.remove()" />`
            : `<span>${escapeHtml(item.format || t("audioTag"))}</span>`;

          return `
            <div class="track-item ${isActive ? "active" : ""} ${isSelected ? "selected" : ""}" data-path="${escapeHtml(item.path)}" data-idx="${idx}">
              <div class="track-select-zone" data-select-path="${escapeHtml(item.path)}" data-select-idx="${idx}" title="${escapeHtml(t("selectZoneTip"))}">
                <input type="checkbox" ${isSelected ? "checked" : ""} tabindex="-1" />
              </div>
              <div class="track-row-main" data-open-track="${escapeHtml(item.path)}">
                <div class="track-thumb-wrap">${coverHtml}</div>
                <div class="track-item-body">
                  <div class="track-item-title">${escapeHtml(displayTitle)}</div>
                  <div class="track-item-sub">${escapeHtml(displaySub)}</div>
                  <div class="track-item-badges">
                    <span class="mini-tag">${escapeHtml(item.format || "")}</span>
                    <span class="mini-tag ${item.has_cover ? "ok" : "warn"}">${escapeHtml(item.has_cover ? t("hasCover") : t("noCoverBadge"))}</span>
                    <span class="mini-tag ${item.lyrics ? "ok" : "warn"}">${escapeHtml(item.lyrics ? t("hasLyrics") : t("noLyricsBadge"))}</span>
                  </div>
                </div>
              </div>
              ${state.viewMode !== "grid" ? removeBtnHtml : ""}
            </div>
          `;
        })
        .join("");
      html += `</div>`;
    }

    contentEl.innerHTML = html;
  }

  function syncTrackCheckboxDOM() {
    $$(".track-item").forEach((el) => {
      const p = el.getAttribute("data-path");
      const checked = state.selectedPaths.has(p);
      el.classList.toggle("selected", checked);
      const chk = el.querySelector('input[type="checkbox"]');
      if (chk) chk.checked = checked;
    });
    updateSelectionSummary();
  }

  let trackDrag = {
    active: false,
    moved: false,
    targetChecked: true,
    startIdx: -1,
    snapshot: new Set(),
  };

  function applyTrackDragRange(endIdx) {
    const visible = getVisibleTracks();
    const lo = Math.min(trackDrag.startIdx, endIdx);
    const hi = Math.max(trackDrag.startIdx, endIdx);
    state.selectedPaths = new Set(trackDrag.snapshot);
    for (let i = lo; i <= hi; i++) {
      if (visible[i]) {
        if (trackDrag.targetChecked) state.selectedPaths.add(visible[i].path);
        else state.selectedPaths.delete(visible[i].path);
      }
    }
    syncTrackCheckboxDOM();
  }

  $("#dir-content").addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    const zone = e.target.closest(".track-select-zone");
    const item = e.target.closest(".track-item");
    if (!item) return;

    const idx = Number(item.getAttribute("data-idx"));
    const p = item.getAttribute("data-path");
    const currentlyChecked = state.selectedPaths.has(p);

    if (zone) {
      e.preventDefault();
      trackDrag = {
        active: true,
        moved: false,
        targetChecked: !currentlyChecked,
        startIdx: idx,
        snapshot: new Set(state.selectedPaths),
      };
      document.body.classList.add("is-drag-selecting");
      applyTrackDragRange(idx);
    } else {
      trackDrag = {
        active: true,
        moved: false,
        targetChecked: !currentlyChecked,
        startIdx: idx,
        snapshot: new Set(state.selectedPaths),
        fromRowBody: true,
      };
    }
  });

  $("#dir-content").addEventListener("mousemove", (e) => {
    if (!trackDrag.active) return;
    const item = e.target.closest(".track-item");
    if (!item) return;
    const idx = Number(item.getAttribute("data-idx"));
    if (idx !== trackDrag.startIdx) {
      trackDrag.moved = true;
      document.body.classList.add("is-drag-selecting");
      applyTrackDragRange(idx);
    } else if (!trackDrag.fromRowBody) {
      applyTrackDragRange(idx);
    }
  });

  window.addEventListener("mouseup", () => {
    if (trackDrag.active) {
      const wasMoved = trackDrag.moved;
      trackDrag.active = false;
      document.body.classList.remove("is-drag-selecting");
      if (wasMoved) {
        trackDrag.suppressNextClick = true;
        setTimeout(() => {
          trackDrag.suppressNextClick = false;
        }, 60);
      }
    }
  });

  $("#dir-content").addEventListener("click", async (e) => {
    if (trackDrag.suppressNextClick) return;
    const remDeskBtn = e.target.closest("[data-remove-desktop]");
    if (remDeskBtn) {
      e.stopPropagation();
      const p = remDeskBtn.getAttribute("data-remove-desktop");
      try {
        const res = await api(`/api/desktop/workspace-item?path=${encodeURIComponent(p)}`, { method: "DELETE" });
        if (state.activePath && (state.activePath === p || state.activePath.startsWith(`${p}/`))) {
          state.activePath = null;
          renderEditor(null);
        }
        if ((res.total_folders || 0) === 0 && (res.total_files || 0) === 0) {
          state.desktopLoaded = false;
          state.currentDir = "";
          state.parentDir = null;
          state.breadcrumbs = [];
          state.folders = [];
          state.tracks = [];
          state.selectedPaths.clear();
          updateScopeUI();
          renderLeftPane();
        } else {
          await loadServerDirectory(state.currentDir, { pushUrl: false });
        }
      } catch (err) {
        toast(err.message, "err");
      }
      return;
    }
    const delBtn = e.target.closest("[data-del-temp]");
    if (delBtn) {
      e.stopPropagation();
      const p = delBtn.getAttribute("data-del-temp");
      try {
        const delUrl = p.startsWith("__local__/")
          ? `/api/desktop/opened-file?path=${encodeURIComponent(p)}`
          : `/api/temp/item?path=${encodeURIComponent(p)}`;
        await api(delUrl, { method: "DELETE" });
        if (state.activePath === p) {
          state.activePath = null;
          renderEditor(null);
        }
        await loadTempTracks();
      } catch (err) {
        toast(err.message, "err");
      }
      return;
    }
    const dirRow = e.target.closest("[data-open-dir]");
    if (dirRow) {
      loadServerDirectory(dirRow.getAttribute("data-open-dir"), { pushUrl: true });
      return;
    }
    if (e.target.closest(".track-select-zone")) return;
    const openRow = e.target.closest("[data-open-track]");
    if (openRow) {
      selectTrack(openRow.getAttribute("data-open-track"));
    }
  });

  $("#queue-filter").addEventListener("input", renderLeftPane);

  $("#btn-select-all").addEventListener("click", () => {
    getVisibleTracks().forEach((item) => state.selectedPaths.add(item.path));
    syncTrackCheckboxDOM();
  });

  $("#btn-clear-select").addEventListener("click", () => {
    state.selectedPaths.clear();
    syncTrackCheckboxDOM();
  });

  // ---------------------------------------------------------------------------
  // Middle Pane: Tag Editor, Local Lyrics Import, Save & Direct Export-Download
  // ---------------------------------------------------------------------------

  function getActiveTrack() {
    return state.tracks.find((item) => item.path === state.activePath) || null;
  }

  function updateTrackInList(updated) {
    const idx = state.tracks.findIndex((item) => item.path === updated.path);
    if (idx >= 0) state.tracks[idx] = updated;
    renderLeftPane();
  }

  function selectTrack(path) {
    state.activePath = path;
    state.pendingCoverUrl = null;
    state.pendingCoverBase64 = null;
    state.clearCoverFlag = false;
    const track = getActiveTrack();
    $$(".track-item").forEach((el) => {
      el.classList.toggle("active", el.getAttribute("data-path") === path);
    });
    renderEditor(track);

    if (track) {
      const hint = track.filename_hint || {};
      $("#search-title").value = track.title || hint.title || "";
      $("#search-artist").value = track.artist || hint.artist || "";
      if ($("#chk-auto-search").checked) {
        runOnlineSearch();
      }
    }
  }

  function renderEditor(track) {
    if (!track) {
      $("#editor-empty").classList.remove("hidden");
      $("#editor-content").classList.add("hidden");
      $("#resizer-middle-v").classList.add("hidden");
      $("#synced-player-card").classList.add("hidden");
      $("#audio-player").pause();
      $("#audio-player").removeAttribute("src");
      return;
    }

    $("#editor-empty").classList.add("hidden");
    $("#editor-content").classList.remove("hidden");
    $("#resizer-middle-v").classList.remove("hidden");
    $("#synced-player-card").classList.remove("hidden");
    // Reset lyrics textarea flex fill so there is never an empty gap on track open
    $("#field-lyrics").style.flex = "";
    $("#field-lyrics").style.height = "";

    $("#track-format-badge").textContent = track.format || "";
    $("#track-filename").textContent = track.filename || track.name || "";
    const isTemp = track.path.startsWith("__temp__/");
    const isLocalDirect = track.path.startsWith("__local__/");
    if (isLocalDirect) {
      $("#track-relpath").textContent = track.display_path || track.path.slice("__local__/".length).replace(/\//g, "\\");
    } else if (isTemp) {
      $("#track-relpath").textContent = t("tempRelpathHint");
    } else if (state.desktopMode && state.desktopRootDir) {
      $("#track-relpath").textContent = `${state.desktopRootDir}\\${track.path.replace(/\//g, "\\")}`;
    } else {
      $("#track-relpath").textContent = `/music/${track.path}`;
    }
    $("#btn-save-track").classList.toggle("hidden", isTemp);
    $("#btn-export-track").classList.toggle("hidden", state.desktopMode);
    $("#btn-export-track").classList.toggle("btn-primary", isTemp && !state.desktopMode);
    $("#btn-export-track").classList.toggle("btn-secondary", !isTemp);

    const techParts = [
      formatDuration(track.duration),
      formatSize(track.size),
      track.bitrate ? `${Math.round(track.bitrate / 1000)} kbps` : "",
      track.sample_rate ? `${(track.sample_rate / 1000).toFixed(1)} kHz` : "",
    ].filter(Boolean);
    $("#track-tech-info").textContent = techParts.join(" · ");

    const encodedPath = encodeURIComponent(track.path);
    const audioEl = $("#audio-player");
    audioEl.pause();
    audioEl.src = `/api/tracks/stream?path=${encodedPath}`;
    $("#audio-seek").value = "0";
    $("#audio-time-cur").textContent = "00:00";
    $("#audio-time-dur").textContent = formatDuration(track.duration);
    syncAudioPlayerUI();
    $("#btn-download-track").href = `/api/tracks/download?path=${encodedPath}`;

    updateCoverPreview(
      track.has_cover ? `/api/tracks/cover?path=${encodedPath}&t=${Date.now()}` : null
    );

    $("#field-title").value = track.title || "";
    $("#field-artist").value = track.artist || "";
    $("#field-album").value = track.album || "";
    $("#field-album-artist").value = track.album_artist || "";
    $("#field-track").value = track.track || "";
    $("#field-year").value = track.year || "";
    $("#field-genre").value = track.genre || "";
    $("#field-lyrics").value = track.lyrics || "";
    $("#save-status").textContent = track.has_lrc_file ? t("lrcExistsHint") : "";
    refreshLiveLyricsFromEditor();
  }

  function updateCoverPreview(src) {
    const img = $("#cover-preview");
    const placeholder = $("#cover-placeholder");
    if (src) {
      img.src = src;
      img.classList.remove("hidden");
      placeholder.classList.add("hidden");
    } else {
      img.removeAttribute("src");
      img.classList.add("hidden");
      placeholder.classList.remove("hidden");
    }
  }

  function buildCurrentEditPayload(track) {
    return {
      path: track.path,
      title: $("#field-title").value,
      artist: $("#field-artist").value,
      album: $("#field-album").value,
      album_artist: $("#field-album-artist").value,
      track: $("#field-track").value,
      year: $("#field-year").value,
      genre: $("#field-genre").value,
      lyrics: $("#field-lyrics").value,
      cover_url: state.pendingCoverUrl,
      cover_base64: state.pendingCoverBase64,
      clear_cover: state.clearCoverFlag,
      export_lrc: $("#chk-export-lrc").checked,
    };
  }

  $("#cover-file-input").addEventListener("change", (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      state.pendingCoverBase64 = reader.result;
      state.pendingCoverUrl = null;
      state.clearCoverFlag = false;
      updateCoverPreview(reader.result);
      $("#save-status").textContent = t("pendingCoverLocal");
    };
    reader.readAsDataURL(file);
    e.target.value = "";
  });

  $("#btn-clear-cover").addEventListener("click", () => {
    state.pendingCoverUrl = null;
    state.pendingCoverBase64 = null;
    state.clearCoverFlag = true;
    updateCoverPreview(null);
    $("#save-status").textContent = t("pendingCoverClear");
  });

  $("#lyrics-file-input").addEventListener("change", async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    try {
      const buf = await file.arrayBuffer();
      let text = "";
      try {
        text = new TextDecoder("utf-8", { fatal: true }).decode(buf);
      } catch (_) {
        text = new TextDecoder("gb18030").decode(buf);
      }
      $("#field-lyrics").value = text.replace(/\r\n/g, "\n").trim();
      refreshLiveLyricsFromEditor();
      $("#save-status").textContent = `${t("toastLoadedLrc")}${file.name}`;
      toast(`${t("toastLoadedLrc")}${file.name}`);
    } catch (err) {
      toast(err.message, "err");
    }
    e.target.value = "";
  });

  $("#btn-parse-filename").addEventListener("click", () => {
    const track = getActiveTrack();
    if (!track || !track.filename_hint) return;
    const { artist, title } = track.filename_hint;
    if (title) $("#field-title").value = title;
    if (artist) $("#field-artist").value = artist;
    $("#search-title").value = title || $("#search-title").value;
    $("#search-artist").value = artist || $("#search-artist").value;
    toast(t("parseFilename"));
  });

  $("#btn-reload-track").addEventListener("click", async () => {
    if (!state.activePath) return;
    try {
      const fresh = await api(`/api/tracks/meta?path=${encodeURIComponent(state.activePath)}`);
      updateTrackInList(fresh);
      selectTrack(fresh.path);
      toast(t("resetChanges"));
    } catch (err) {
      toast(err.message, "err");
    }
  });

  // Save directly into server original file
  $("#btn-save-track").addEventListener("click", async () => {
    const track = getActiveTrack();
    if (!track) return;
    const btn = $("#btn-save-track");
    btn.disabled = true;
    btn.textContent = t("saving");
    try {
      const res = await api("/api/tracks/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildCurrentEditPayload(track)),
      });
      state.pendingCoverUrl = null;
      state.pendingCoverBase64 = null;
      state.clearCoverFlag = false;
      updateTrackInList(res.track);
      renderEditor(res.track);
      $("#save-status").textContent = t("saveToServer");
      toast(`${t("toastSaved")}${track.filename || track.name}`);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = t("saveToServer");
    }
  });

  // Export modified audio directly to local Windows computer WITHOUT altering server file
  $("#btn-export-track").addEventListener("click", async () => {
    const track = getActiveTrack();
    if (!track) return;
    const btn = $("#btn-export-track");
    btn.disabled = true;
    btn.textContent = t("exporting");
    try {
      const resp = await fetch("/api/tracks/export", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildCurrentEditPayload(track)),
      });
      if (resp.status === 401) {
        showLogin();
        return;
      }
      if (!resp.ok) {
        const errData = await resp.json().catch(() => ({}));
        throw new Error(errData.detail || "Export failed");
      }
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = track.filename || track.name || "music.mp3";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      toast(`${t("toastExported")}${track.filename || track.name}`);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      btn.disabled = false;
      btn.textContent = t("exportDownload");
    }
  });

  // ---------------------------------------------------------------------------
  // Right Pane: Source Dropdown Menu (with Swipe Multi-Select) & Search
  // ---------------------------------------------------------------------------

  function renderSourceDropdown() {
    $("#btn-source-menu").textContent = t("sourcesBtn", { n: state.selectedSources.size });
    const isEn = getLang() === "en";
    $("#source-list").innerHTML = ALL_SOURCES.map((s, idx) => {
      const checked = state.selectedSources.has(s.key);
      const name = isEn ? s.en : s.zh;
      const tag =
        s.key === "spotify" && state.spotifyConfigured
          ? t("spotifyConfigured")
          : isEn
          ? s.tagEn
          : s.tagZh;
      return `
        <div class="source-option ${checked ? "checked" : ""}" data-src-key="${s.key}" data-src-idx="${idx}">
          <input type="checkbox" ${checked ? "checked" : ""} tabindex="-1" />
          <span class="source-option-name">${escapeHtml(name)}</span>
          <span class="source-option-tag">${escapeHtml(tag)}</span>
        </div>
      `;
    }).join("");
  }

  function syncSourceDropdownDOM() {
    $("#btn-source-menu").textContent = t("sourcesBtn", { n: state.selectedSources.size });
    $$(".source-option").forEach((el) => {
      const key = el.getAttribute("data-src-key");
      const checked = state.selectedSources.has(key);
      el.classList.toggle("checked", checked);
      const chk = el.querySelector('input[type="checkbox"]');
      if (chk) chk.checked = checked;
    });
    saveSources();
  }

  let srcDrag = {
    active: false,
    targetChecked: true,
    startIdx: -1,
    snapshot: new Set(),
  };

  function applySourceDragRange(endIdx) {
    const lo = Math.min(srcDrag.startIdx, endIdx);
    const hi = Math.max(srcDrag.startIdx, endIdx);
    state.selectedSources = new Set(srcDrag.snapshot);
    for (let i = lo; i <= hi; i++) {
      if (ALL_SOURCES[i]) {
        if (srcDrag.targetChecked) state.selectedSources.add(ALL_SOURCES[i].key);
        else state.selectedSources.delete(ALL_SOURCES[i].key);
      }
    }
    syncSourceDropdownDOM();
  }

  $("#source-list").addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    const opt = e.target.closest(".source-option");
    if (!opt) return;
    e.preventDefault();
    const key = opt.getAttribute("data-src-key");
    const idx = Number(opt.getAttribute("data-src-idx"));
    srcDrag = {
      active: true,
      targetChecked: !state.selectedSources.has(key),
      startIdx: idx,
      snapshot: new Set(state.selectedSources),
    };
    document.body.classList.add("is-drag-selecting");
    applySourceDragRange(idx);
  });

  $("#source-list").addEventListener("mousemove", (e) => {
    if (!srcDrag.active) return;
    const opt = e.target.closest(".source-option");
    if (!opt) return;
    applySourceDragRange(Number(opt.getAttribute("data-src-idx")));
  });

  window.addEventListener("mouseup", () => {
    if (srcDrag.active) {
      srcDrag.active = false;
      document.body.classList.remove("is-drag-selecting");
    }
  });

  $("#btn-source-menu").addEventListener("click", (e) => {
    e.stopPropagation();
    renderSourceDropdown();
    $("#source-dropdown").classList.toggle("hidden");
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".source-menu-wrap")) {
      $("#source-dropdown").classList.add("hidden");
    }
  });

  $("#btn-src-all").addEventListener("click", () => {
    state.selectedSources = new Set(ALL_SOURCES.map((s) => s.key));
    syncSourceDropdownDOM();
  });
  $("#btn-src-cn").addEventListener("click", () => {
    state.selectedSources = new Set(CN_SOURCES);
    syncSourceDropdownDOM();
  });
  $("#btn-src-none").addEventListener("click", () => {
    state.selectedSources.clear();
    syncSourceDropdownDOM();
  });

  function getSelectedSources() {
    return Array.from(state.selectedSources);
  }

  async function runOnlineSearch() {
    const title = $("#search-title").value.trim();
    const artist = $("#search-artist").value.trim();
    const sources = getSelectedSources();
    if (!title && !artist) {
      toast(getLang() === "en" ? "Enter title or artist first" : "请先输入歌名或歌手", "err");
      return;
    }
    if (!sources.length) {
      toast(getLang() === "en" ? "Select at least one source" : "请至少选择一个刮削源", "err");
      return;
    }

    $("#search-loading").classList.remove("hidden");
    $("#btn-do-search").disabled = true;
    try {
      const data = await api("/api/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title, artist, sources }),
      });
      state.lastSearchResults = data;
      renderSearchResults(data);
    } catch (err) {
      toast(err.message, "err");
    } finally {
      $("#search-loading").classList.add("hidden");
      $("#btn-do-search").disabled = false;
    }
  }

  function renderSearchResults(data) {
    const combined = (data && data.combined) || [];
    const meta = (data && data.metadata) || [];
    const covers = (data && data.covers) || [];
    const lyrics = (data && data.lyrics) || [];

    $("#cnt-combined").textContent = String(combined.length);
    $("#cnt-meta").textContent = String(meta.length);
    $("#cnt-covers").textContent = String(covers.length);
    $("#cnt-lyrics").textContent = String(lyrics.length);

    // Tab 1: Combined (All-in-One: Metadata + Cover + Lyrics)
    $("#panel-combined").innerHTML = combined.length
      ? combined
          .map((m, idx) => {
            const thumb = m.cover_thumb
              ? `<img src="/api/proxy/image?url=${encodeURIComponent(m.cover_thumb)}" loading="lazy" alt="" onerror="this.parentElement.textContent='${escapeHtml(t("noImg"))}'" />`
              : escapeHtml(t("noImg"));
            const sub = [m.artist, m.album, m.year, formatDuration(m.duration)]
              .filter(Boolean)
              .join(" · ");
            const hasLrc = Boolean(m.lyrics);
            const lrcBadge = hasLrc
              ? `<span class="mini-tag ok">${escapeHtml(m.lyrics_synced ? t("withSyncedLrc") : t("withPlainLrc"))}</span>`
              : `<span class="mini-tag warn">${escapeHtml(t("withoutLrc"))}</span>`;
            return `
              <div class="cand-card">
                <div class="cand-thumb-wrap">${thumb}</div>
                <div class="cand-body">
                  <div class="cand-title">${escapeHtml(m.title)}</div>
                  <div class="cand-meta">
                    <span class="mini-tag">${escapeHtml(m.source)}</span>
                    ${lrcBadge}
                    <span>${escapeHtml(sub)}</span>
                  </div>
                  <div class="cand-actions">
                    <button class="btn btn-xs btn-primary" data-apply-combined="${idx}">${escapeHtml(t("applyAllFull"))}</button>
                  </div>
                </div>
              </div>
            `;
          })
          .join("")
      : `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("noMetaFound"))}</p></div>`;

    // Tab 2: Metadata Only (single clean Apply Metadata button)
    $("#panel-metadata").innerHTML = meta.length
      ? meta
          .map((m, idx) => {
            const thumb = m.cover_thumb
              ? `<img src="/api/proxy/image?url=${encodeURIComponent(m.cover_thumb)}" loading="lazy" alt="" onerror="this.parentElement.textContent='${escapeHtml(t("noImg"))}'" />`
              : escapeHtml(t("noImg"));
            const sub = [m.artist, m.album, m.year, formatDuration(m.duration)]
              .filter(Boolean)
              .join(" · ");
            return `
              <div class="cand-card">
                <div class="cand-thumb-wrap">${thumb}</div>
                <div class="cand-body">
                  <div class="cand-title">${escapeHtml(m.title)}</div>
                  <div class="cand-meta">
                    <span class="mini-tag">${escapeHtml(m.source)}</span>
                    <span>${escapeHtml(sub)}</span>
                  </div>
                  <div class="cand-actions">
                    <button class="btn btn-xs btn-primary" data-apply-meta="${idx}">${escapeHtml(t("applyMetaOnly"))}</button>
                  </div>
                </div>
              </div>
            `;
          })
          .join("")
      : `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("noMetaFound"))}</p></div>`;

    // Tab 3: Covers
    $("#panel-covers").innerHTML = covers.length
      ? `<div class="cover-grid">${covers
          .map(
            (c, idx) => `
          <div class="cover-tile" data-apply-cover="${idx}">
            <img src="/api/proxy/image?url=${encodeURIComponent(c.thumb)}" loading="lazy" alt="" onerror="this.closest('.cover-tile').remove()" />
            <div class="cover-tile-info">
              <div class="label">${escapeHtml(c.label || "")}</div>
              <div class="muted">${escapeHtml(c.source)}</div>
            </div>
          </div>
        `
          )
          .join("")}</div>`
      : `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("noCoverFound"))}</p></div>`;

    // Tab 4: Lyrics (Full scrollable + bottom-edge resizable!)
    $("#panel-lyrics").innerHTML = lyrics.length
      ? lyrics
          .map((l, idx) => {
            return `
              <div class="cand-card">
                <div class="cand-body">
                  <div class="cand-title">${escapeHtml(l.title || "")}</div>
                  <div class="cand-meta">
                    <span class="mini-tag">${escapeHtml(l.source)}</span>
                    <span class="mini-tag ${l.synced ? "ok" : ""}">${escapeHtml(l.synced ? t("syncedLrc") : t("plainLyrics"))}</span>
                    <span>${escapeHtml([l.artist, l.album].filter(Boolean).join(" · "))}</span>
                  </div>
                  <div class="lrc-preview-box">
                    <pre class="lrc-preview">${escapeHtml(l.lyrics)}</pre>
                    <div class="lrc-card-resize-handle"><span class="lyrics-grip"></span></div>
                  </div>
                  <div class="cand-actions">
                    <button class="btn btn-xs btn-primary" data-apply-lyrics="${idx}">${escapeHtml(t("applyLyrics"))}</button>
                  </div>
                </div>
              </div>
            `;
          })
          .join("")
      : `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("noLyricsFound"))}</p></div>`;
  }

  $("#search-form").addEventListener("submit", (e) => {
    e.preventDefault();
    $("#source-dropdown").classList.add("hidden");
    runOnlineSearch();
  });

  $("#btn-quick-search").addEventListener("click", () => {
    $("#search-title").value = $("#field-title").value.trim() || $("#search-title").value;
    $("#search-artist").value = $("#field-artist").value.trim() || $("#search-artist").value;
    runOnlineSearch();
  });

  $$(".tab").forEach((tabBtn) => {
    tabBtn.addEventListener("click", () => {
      const target = tabBtn.getAttribute("data-tab");
      $$(".tab").forEach((b) => b.classList.toggle("active", b === tabBtn));
      $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${target}`));
    });
  });

  // Delegated vertical resizer for right-panel lyrics cards
  $(".tab-panels").addEventListener("mousedown", (e) => {
    const handle = e.target.closest(".lrc-card-resize-handle");
    if (!handle) return;
    e.preventDefault();
    const box = handle.closest(".lrc-preview-box");
    const pre = box && box.querySelector(".lrc-preview");
    if (!pre) return;
    const startY = e.clientY;
    const startH = pre.getBoundingClientRect().height;
    handle.classList.add("active");
    document.body.classList.add("is-resizing");

    function onMove(ev) {
      const nextH = Math.max(76, Math.min(520, Math.round(startH + (ev.clientY - startY))));
      pre.style.height = `${nextH}px`;
    }

    function onUp() {
      handle.classList.remove("active");
      document.body.classList.remove("is-resizing");
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    }

    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
  });

  $(".tab-panels").addEventListener("click", (e) => {
    // All-in-one: Metadata + Cover + Lyrics
    const combinedBtn = e.target.closest("[data-apply-combined]");
    if (combinedBtn) {
      const idx = Number(combinedBtn.getAttribute("data-apply-combined"));
      const m = (state.lastSearchResults.combined || [])[idx];
      if (!m) return;
      if (m.title) $("#field-title").value = m.title;
      if (m.artist) $("#field-artist").value = m.artist;
      if (m.album) $("#field-album").value = m.album;
      if (m.album_artist) $("#field-album-artist").value = m.album_artist;
      if (m.track) $("#field-track").value = m.track;
      if (m.year) $("#field-year").value = m.year;
      if (m.genre) $("#field-genre").value = m.genre;
      if (m.cover_url) {
        state.pendingCoverUrl = m.cover_url;
        state.pendingCoverBase64 = null;
        state.clearCoverFlag = false;
        updateCoverPreview(`/api/proxy/image?url=${encodeURIComponent(m.cover_url)}`);
      }
      if (m.lyrics) {
        $("#field-lyrics").value = m.lyrics;
        refreshLiveLyricsFromEditor();
      }
      $("#save-status").textContent = t("pendingMetaHint");
      toast(
        m.lyrics
          ? getLang() === "en"
            ? "Applied metadata, cover & lyrics"
            : "已一键应用元数据、封面与歌词"
          : getLang() === "en"
          ? "Applied metadata & cover (no lyrics found for this match)"
          : "已应用元数据与封面（该条暂无匹配歌词）"
      );
      return;
    }

    // Metadata Only
    const metaBtn = e.target.closest("[data-apply-meta]");
    if (metaBtn) {
      const idx = Number(metaBtn.getAttribute("data-apply-meta"));
      const m = (state.lastSearchResults.metadata || [])[idx];
      if (!m) return;
      if (m.title) $("#field-title").value = m.title;
      if (m.artist) $("#field-artist").value = m.artist;
      if (m.album) $("#field-album").value = m.album;
      if (m.album_artist) $("#field-album-artist").value = m.album_artist;
      if (m.track) $("#field-track").value = m.track;
      if (m.year) $("#field-year").value = m.year;
      if (m.genre) $("#field-genre").value = m.genre;
      $("#save-status").textContent = t("pendingMetaHint");
      toast(t("applyMetaOnly"));
      return;
    }

    const coverTile = e.target.closest("[data-apply-cover]");
    if (coverTile) {
      const idx = Number(coverTile.getAttribute("data-apply-cover"));
      const c = (state.lastSearchResults.covers || [])[idx];
      if (!c) return;
      state.pendingCoverUrl = c.url;
      state.pendingCoverBase64 = null;
      state.clearCoverFlag = false;
      updateCoverPreview(`/api/proxy/image?url=${encodeURIComponent(c.url)}`);
      $("#save-status").textContent = t("pendingCoverHint");
      toast(t("tabCovers"));
      return;
    }

    const lrcBtn = e.target.closest("[data-apply-lyrics]");
    if (lrcBtn) {
      const idx = Number(lrcBtn.getAttribute("data-apply-lyrics"));
      const l = (state.lastSearchResults.lyrics || [])[idx];
      if (!l) return;
      $("#field-lyrics").value = l.lyrics;
      refreshLiveLyricsFromEditor();
      $("#save-status").textContent = t("pendingLrcHint");
      toast(t("applyLyrics"));
    }
  });

  // ---------------------------------------------------------------------------
  // Local File Upload & Full-Window Drag-and-Drop (Ephemeral /tmp Staging!)
  // ---------------------------------------------------------------------------

  async function uploadFiles(fileList) {
    if (!fileList || !fileList.length) return;
    const formData = new FormData();
    for (const file of fileList) {
      formData.append("files", file);
    }
    formData.append("temp_only", "true");
    toast(
      getLang() === "en"
        ? `Importing ${fileList.length} file(s) to Local Temp...`
        : `正在导入 ${fileList.length} 个文件到本机暂存区...`
    );
    try {
      const data = await api("/api/fs/upload", {
        method: "POST",
        body: formData,
      });
      if (data.tracks && data.tracks.length) {
        toast(
          getLang() === "en"
            ? `Imported ${data.tracks.length} track(s) (server /music untouched)`
            : `已导入 ${data.tracks.length} 首歌曲至本机暂存区（未写入服务器音乐目录）`
        );
        await loadTempTracks();
        selectTrack(data.tracks[0].path);
      }
      if (data.skipped && data.skipped.length) {
        toast(
          getLang() === "en"
            ? `Skipped ${data.skipped.length} unsupported file(s)`
            : `跳过 ${data.skipped.length} 个不支持的文件`,
          "err"
        );
      }
    } catch (err) {
      toast(err.message, "err");
    }
  }

  $("#quick-upload-input").addEventListener("change", (e) => {
    uploadFiles(e.target.files);
    e.target.value = "";
  });

  // Global whole-window drag-and-drop from Windows File Explorer
  let windowDragDepth = 0;
  const dropOverlay = $("#global-drop-overlay");

  function hasFilePayload(dt) {
    if (!dt || !dt.types) return false;
    return Array.from(dt.types).includes("Files");
  }

  window.addEventListener("dragenter", (e) => {
    if (!hasFilePayload(e.dataTransfer)) return;
    e.preventDefault();
    windowDragDepth++;
    dropOverlay.classList.remove("hidden");
  });

  window.addEventListener("dragover", (e) => {
    if (!hasFilePayload(e.dataTransfer)) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  });

  window.addEventListener("dragleave", (e) => {
    if (!hasFilePayload(e.dataTransfer)) return;
    windowDragDepth = Math.max(0, windowDragDepth - 1);
    if (windowDragDepth === 0) {
      dropOverlay.classList.add("hidden");
    }
  });

  window.addEventListener("drop", (e) => {
    if (!hasFilePayload(e.dataTransfer)) return;
    e.preventDefault();
    windowDragDepth = 0;
    dropOverlay.classList.add("hidden");
    // In desktop pywebview mode, native DOMEventHandler dispatches 'mts-desktop-files-dropped' with full OS paths
    if (state.desktopMode && window.pywebview && window.pywebview.api) {
      return;
    }
    if (e.dataTransfer.files && e.dataTransfer.files.length) {
      uploadFiles(e.dataTransfer.files);
    }
  });

  // ---------------------------------------------------------------------------
  // 2-Pane Batch Scrape Studio (Left Track List + Right Before/After & Candidate Switcher)
  // ---------------------------------------------------------------------------

  let batchPreviewItems = [];
  let batchActiveIdx = -1;
  let batchCandTab = "combined"; // "combined" | "metadata" | "covers" | "lyrics"

  function getBatchTargets() {
    if (state.selectedPaths.size > 0) return Array.from(state.selectedPaths);
    return state.tracks.map((item) => item.path);
  }

  function getReadyBatchItems() {
    return batchPreviewItems.filter((item) => item.ok && item.has_changes && !item._saved);
  }

  function recomputeBatchItemChanges(item) {
    const cur = item.current || {};
    const prop = item.proposed || {};
    const changed = [];
    for (const f of ["title", "artist", "album", "album_artist", "track", "year", "genre"]) {
      const nv = prop[f] !== undefined ? String(prop[f]).trim() : "";
      if (nv && nv !== String(cur[f] || "").trim()) changed.push(f);
    }
    if (prop.lyrics && String(prop.lyrics).trim() !== String(cur.lyrics || "").trim()) {
      changed.push("lyrics");
    }
    if (prop.cover_url) changed.push("cover");
    item.changed_fields = changed;
    item.has_changes = changed.length > 0;
  }

  function applyCandidateToBatchItem(item, cand, mode) {
    const cur = item.current || {};
    const overwrite = $("#batch-overwrite").checked;
    const scrapeCover = $("#batch-cover").checked;
    const scrapeLyrics = $("#batch-lyrics").checked;
    if (!item.proposed) item.proposed = {};

    if (mode === "combined" || mode === "metadata") {
      for (const f of ["title", "artist", "album", "album_artist", "track", "year", "genre"]) {
        const val = String(cand[f] || "").trim();
        if (val && (overwrite || !cur[f])) {
          item.proposed[f] = val;
        } else if (overwrite) {
          delete item.proposed[f];
        }
      }
      item.source = cand.source || item.source || "";
      item.ok = true;
    }

    if (mode === "combined") {
      if (scrapeCover && cand.cover_url && (overwrite || !cur.has_cover)) {
        item.proposed.cover_url = cand.cover_url;
        item.cover_thumb = cand.cover_thumb || cand.cover_url;
      }
      if (scrapeLyrics && cand.lyrics && (overwrite || !cur.lyrics)) {
        item.proposed.lyrics = cand.lyrics;
      }
    } else if (mode === "cover") {
      item.proposed.cover_url = cand.url;
      item.cover_thumb = cand.thumb || cand.url;
      item.ok = true;
    } else if (mode === "lyrics") {
      item.proposed.lyrics = cand.lyrics;
      item.ok = true;
    }

    recomputeBatchItemChanges(item);
  }

  function renderBatchStudio() {
    const sidebarEl = $("#batch-sidebar");
    const detailEl = $("#batch-detail-pane");
    const readyCount = getReadyBatchItems().length;
    const savedCount = batchPreviewItems.filter((item) => item._saved).length;
    const hasInvalid = batchPreviewItems.some((item) => !item.ok || !item.has_changes);

    $("#btn-batch-prune").classList.toggle("hidden", !hasInvalid);
    const commitBtn = $("#btn-commit-batch");
    commitBtn.disabled = readyCount === 0;
    commitBtn.textContent = t("commitBatchSave", { n: readyCount });
    $("#batch-summary-text").textContent = batchPreviewItems.length
      ? t("batchSummary", {
          total: batchPreviewItems.length,
          ready: readyCount,
          saved: savedCount,
        })
      : "";

    if (!batchPreviewItems.length) {
      batchActiveIdx = -1;
      sidebarEl.innerHTML = `<div class="empty-state small-empty"><p class="muted small">${escapeHtml(t("batchEmptySidebar"))}</p></div>`;
      detailEl.innerHTML = `<div class="empty-state full"><p class="muted">${escapeHtml(t("batchEmptyPreview"))}</p></div>`;
      return;
    }

    if (batchActiveIdx < 0 || batchActiveIdx >= batchPreviewItems.length) {
      batchActiveIdx = 0;
    }

    // 1. Render Left Track List
    sidebarEl.innerHTML = batchPreviewItems
      .map((item, idx) => {
        const active = idx === batchActiveIdx ? "active" : "";
        const statusClass = item._saved
          ? "ok"
          : !item.ok
          ? "err"
          : item.has_changes
          ? "warn"
          : "";
        const statusText = item._saved
          ? t("batchStatusSaved")
          : !item.ok
          ? t("batchStatusFailed")
          : item.has_changes
          ? t("batchStatusReady")
          : t("batchStatusNoChange");
        return `
          <div class="batch-nav-item ${active}" data-batch-select="${idx}">
            <div class="batch-nav-body">
              <div class="batch-nav-name" title="${escapeHtml(item.filename || item.path)}">${escapeHtml(item.filename || item.path)}</div>
              <div class="batch-nav-meta">
                ${item.source ? `<span class="mini-tag">${escapeHtml(item.source)}</span>` : ""}
                <span class="mini-tag ${statusClass}">${escapeHtml(statusText)}</span>
              </div>
            </div>
            ${
              item._saved
                ? ""
                : `<button type="button" class="btn btn-xs btn-ghost danger-text" data-batch-remove="${idx}">${escapeHtml(t("batchRemoveItem"))}</button>`
            }
          </div>
        `;
      })
      .join("");

    // 2. Render Right Detail Pane (Before/After + Candidate Switcher)
    const item = batchPreviewItems[batchActiveIdx];
    const cur = item.current || {};
    const prop = item.proposed || {};
    const cands = item.candidates || { combined: [], covers: [], lyrics: [] };
    const combinedList = cands.combined || [];
    const coverList = cands.covers || [];
    const lyricList = cands.lyrics || [];

    const fieldLabels =
      getLang() === "en"
        ? [
            ["title", "Title"],
            ["artist", "Artist"],
            ["album", "Album"],
            ["album_artist", "Alb.Art"],
            ["year", "Year"],
            ["genre", "Genre"],
          ]
        : [
            ["title", "歌名"],
            ["artist", "歌手"],
            ["album", "专辑"],
            ["album_artist", "专辑歌手"],
            ["year", "年份"],
            ["genre", "流派"],
          ];

    const origCoverHtml = cur.has_cover
      ? `<img src="/api/tracks/cover?path=${encodeURIComponent(item.path)}&m=${cur.mtime || 0}" loading="lazy" alt="" onerror="this.parentElement.textContent='${escapeHtml(t("noCover"))}'" />`
      : escapeHtml(t("noCover"));

    const afterCoverHtml = item.cover_thumb
      ? `<img src="/api/proxy/image?url=${encodeURIComponent(item.cover_thumb)}" loading="lazy" alt="" onerror="this.parentElement.textContent='${escapeHtml(t("noImg"))}'" />`
      : origCoverHtml;

    const beforeRows = fieldLabels
      .map(([key, label]) => {
        const oldVal = String(cur[key] || "").trim();
        return `
          <div class="batch-diff-row" title="${escapeHtml(oldVal || "-")}">
            <span class="batch-diff-key">${escapeHtml(label)}</span>
            <span class="batch-diff-val ${oldVal ? "" : "empty-val"}">${escapeHtml(oldVal || "-")}</span>
          </div>
        `;
      })
      .join("");

    const afterRows = item.ok
      ? fieldLabels
          .map(([key, label]) => {
            const oldVal = String(cur[key] || "").trim();
            const hasNew = prop[key] !== undefined && String(prop[key]).trim() !== "";
            const finalVal = hasNew ? String(prop[key]).trim() : oldVal;
            const changed = Boolean(hasNew && finalVal !== oldVal);
            return `
              <div class="batch-diff-row" title="${escapeHtml(finalVal || "-")}">
                <span class="batch-diff-key">${escapeHtml(label)}</span>
                <span class="batch-diff-val ${changed ? "changed" : finalVal ? "" : "empty-val"}">${escapeHtml(finalVal || "-")}</span>
              </div>
            `;
          })
          .join("")
      : `<div class="muted small">${escapeHtml(item.message || "")}</div>`;

    const origLyrics = String(cur.lyrics || "").trim();
    const newLyrics = String(prop.lyrics || "").trim();
    const afterLyrics = newLyrics || origLyrics;
    const lyricsChanged = Boolean(newLyrics && newLyrics !== origLyrics);

    // Candidate Switcher content
    let candContentHtml = "";
    if (batchCandTab === "combined") {
      candContentHtml = combinedList.length
        ? `<div class="batch-cand-list">${combinedList
            .map((m, ci) => {
              const selected = item.selected_cand_idx === ci;
              const thumb = m.cover_thumb
                ? `<img src="/api/proxy/image?url=${encodeURIComponent(m.cover_thumb)}" loading="lazy" alt="" onerror="this.parentElement.textContent='${escapeHtml(t("noImg"))}'" />`
                : escapeHtml(t("noImg"));
              const sub = [m.artist, m.album, m.year, formatDuration(m.duration)].filter(Boolean).join(" · ");
              const lrcBadge = m.lyrics
                ? `<span class="mini-tag ok">${escapeHtml(m.lyrics_synced ? t("withSyncedLrc") : t("withPlainLrc"))}</span>`
                : `<span class="mini-tag warn">${escapeHtml(t("withoutLrc"))}</span>`;
              return `
                <div class="batch-cand-card ${selected ? "selected" : ""}">
                  <div class="cand-thumb-wrap">${thumb}</div>
                  <div class="cand-body">
                    <div class="cand-title">${escapeHtml(m.title)}</div>
                    <div class="cand-meta">
                      <span class="mini-tag">${escapeHtml(m.source)}</span>
                      ${lrcBadge}
                      <span>${escapeHtml(sub)}</span>
                    </div>
                    <div class="cand-actions">
                      <button type="button" class="btn btn-xs ${selected ? "btn-accent" : "btn-primary"}" data-batch-use-combined="${ci}">${escapeHtml(selected ? t("batchSelectedCand") : t("batchUseCand"))}</button>
                    </div>
                  </div>
                </div>
              `;
            })
            .join("")}</div>`
        : `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("noMetaFound"))}</p></div>`;
    } else if (batchCandTab === "metadata") {
      candContentHtml = combinedList.length
        ? `<div class="batch-cand-list">${combinedList
            .map((m, ci) => {
              const thumb = m.cover_thumb
                ? `<img src="/api/proxy/image?url=${encodeURIComponent(m.cover_thumb)}" loading="lazy" alt="" onerror="this.parentElement.textContent='${escapeHtml(t("noImg"))}'" />`
                : escapeHtml(t("noImg"));
              const sub = [m.artist, m.album, m.year, formatDuration(m.duration)].filter(Boolean).join(" · ");
              return `
                <div class="batch-cand-card">
                  <div class="cand-thumb-wrap">${thumb}</div>
                  <div class="cand-body">
                    <div class="cand-title">${escapeHtml(m.title)}</div>
                    <div class="cand-meta">
                      <span class="mini-tag">${escapeHtml(m.source)}</span>
                      <span>${escapeHtml(sub)}</span>
                    </div>
                    <div class="cand-actions">
                      <button type="button" class="btn btn-xs btn-primary" data-batch-use-meta="${ci}">${escapeHtml(t("applyMetaOnly"))}</button>
                    </div>
                  </div>
                </div>
              `;
            })
            .join("")}</div>`
        : `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("noMetaFound"))}</p></div>`;
    } else if (batchCandTab === "covers") {
      candContentHtml = coverList.length
        ? `<div class="cover-grid">${coverList
            .map(
              (c, ci) => `
            <div class="cover-tile" data-batch-use-cover="${ci}">
              <img src="/api/proxy/image?url=${encodeURIComponent(c.thumb)}" loading="lazy" alt="" onerror="this.closest('.cover-tile').remove()" />
              <div class="cover-tile-info">
                <div class="label">${escapeHtml(c.label || "")}</div>
                <div class="muted">${escapeHtml(c.source)}</div>
              </div>
            </div>
          `
            )
            .join("")}</div>`
        : `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("noCoverFound"))}</p></div>`;
    } else if (batchCandTab === "lyrics") {
      candContentHtml = lyricList.length
        ? `<div class="batch-cand-list lrc-mode">${lyricList
            .map(
              (l, ci) => `
            <div class="batch-cand-card">
              <div class="cand-body">
                <div class="cand-title">${escapeHtml(l.title || "")}</div>
                <div class="cand-meta">
                  <span class="mini-tag">${escapeHtml(l.source)}</span>
                  <span class="mini-tag ${l.synced ? "ok" : ""}">${escapeHtml(l.synced ? t("syncedLrc") : t("plainLyrics"))}</span>
                  <span>${escapeHtml([l.artist, l.album].filter(Boolean).join(" · "))}</span>
                </div>
                <div class="lrc-preview-box">
                  <pre class="lrc-preview">${escapeHtml(l.lyrics)}</pre>
                  <div class="lrc-card-resize-handle"><span class="lyrics-grip"></span></div>
                </div>
                <div class="cand-actions">
                  <button type="button" class="btn btn-xs btn-primary" data-batch-use-lyrics="${ci}">${escapeHtml(t("applyLyrics"))}</button>
                </div>
              </div>
            </div>
          `
            )
            .join("")}</div>`
        : `<div class="empty-state small-empty"><p class="muted">${escapeHtml(t("noLyricsFound"))}</p></div>`;
    }

    detailEl.innerHTML = `
      <div class="batch-item-card ${item._saved ? "saved" : !item.ok ? "failed" : ""}">
        <div class="batch-card-topbar">
          <div class="batch-item-head">
            <span class="batch-item-filename">${escapeHtml(item.filename || item.path)}</span>
            ${item.source ? `<span class="mini-tag">${escapeHtml(item.source)}</span>` : ""}
            ${prop.cover_url ? `<span class="mini-tag ok">${escapeHtml(t("batchCoverUpdated"))}</span>` : ""}
            ${lyricsChanged ? `<span class="mini-tag ok">${escapeHtml(t("batchLyricsUpdated"))}</span>` : ""}
          </div>
          ${
            item._saved
              ? ""
              : `<button type="button" class="btn btn-xs btn-ghost danger-text" data-batch-remove="${batchActiveIdx}">${escapeHtml(t("batchRemoveItem"))}</button>`
          }
        </div>

        <div class="batch-compare-grid">
          <div class="batch-compare-col before">
            <div class="batch-col-title">
              <span>${escapeHtml(t("batchBeforeTitle"))}</span>
              <span class="mini-tag ${cur.has_cover ? "ok" : "warn"}">${escapeHtml(cur.has_cover ? t("hasCover") : t("noCoverBadge"))}</span>
            </div>
            <div class="batch-col-top">
              <div class="batch-cover-thumb">${origCoverHtml}</div>
              <div class="batch-meta-list">${beforeRows}</div>
            </div>
            <div class="batch-lrc-box">
              <pre class="batch-lrc-pre ${origLyrics ? "" : "empty-lrc"}">${escapeHtml(origLyrics || t("batchNoLyricsOrig"))}</pre>
              <div class="batch-lrc-resize-handle"><span class="lyrics-grip"></span></div>
            </div>
          </div>

          <div class="batch-compare-col after">
            <div class="batch-col-title">
              <span>${escapeHtml(t("batchAfterTitle"))}</span>
              <span class="mini-tag ${prop.cover_url ? "ok" : ""}">${escapeHtml(prop.cover_url ? t("batchCoverUpdated") : t("batchCoverKeep"))}</span>
            </div>
            <div class="batch-col-top">
              <div class="batch-cover-thumb">${afterCoverHtml}</div>
              <div class="batch-meta-list">${afterRows}</div>
            </div>
            <div class="batch-lrc-box">
              <pre class="batch-lrc-pre ${afterLyrics ? "" : "empty-lrc"}">${escapeHtml(afterLyrics || t("batchNoLyricsOrig"))}</pre>
              <div class="batch-lrc-resize-handle"><span class="lyrics-grip"></span></div>
            </div>
          </div>
        </div>
      </div>

      ${
        item._saved
          ? ""
          : `
        <div class="batch-cand-section">
          <div class="batch-cand-header">
            <span class="muted small">${escapeHtml(t("batchCandHeader"))}</span>
            <div class="batch-cand-tabs">
              <button type="button" class="batch-cand-tab ${batchCandTab === "combined" ? "active" : ""}" data-batch-tab="combined">${escapeHtml(t("tabCombined"))} (${combinedList.length})</button>
              <button type="button" class="batch-cand-tab ${batchCandTab === "metadata" ? "active" : ""}" data-batch-tab="metadata">${escapeHtml(t("tabMetadata"))} (${combinedList.length})</button>
              <button type="button" class="batch-cand-tab ${batchCandTab === "covers" ? "active" : ""}" data-batch-tab="covers">${escapeHtml(t("tabCovers"))} (${coverList.length})</button>
              <button type="button" class="batch-cand-tab ${batchCandTab === "lyrics" ? "active" : ""}" data-batch-tab="lyrics">${escapeHtml(t("tabLyrics"))} (${lyricList.length})</button>
            </div>
          </div>
          ${candContentHtml}
        </div>
      `
      }
    `;
  }

  // Delegated vertical resizers inside Batch Detail Pane (Before/After synced + lyrics candidates)
  $("#batch-detail-pane").addEventListener("mousedown", (e) => {
    const syncHandle = e.target.closest(".batch-lrc-resize-handle");
    if (syncHandle) {
      e.preventDefault();
      const card = syncHandle.closest(".batch-item-card");
      const pres = card ? Array.from(card.querySelectorAll(".batch-lrc-pre")) : [];
      if (!pres.length) return;
      const startY = e.clientY;
      const startH = pres[0].getBoundingClientRect().height;
      syncHandle.classList.add("active");
      document.body.classList.add("is-resizing");
      function onMove(ev) {
        const nextH = Math.max(68, Math.min(500, Math.round(startH + (ev.clientY - startY))));
        pres.forEach((el) => {
          el.style.height = `${nextH}px`;
        });
      }
      function onUp() {
        syncHandle.classList.remove("active");
        document.body.classList.remove("is-resizing");
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      }
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
      return;
    }

    const candHandle = e.target.closest(".lrc-card-resize-handle");
    if (candHandle) {
      e.preventDefault();
      const pre = candHandle.closest(".lrc-preview-box")?.querySelector(".lrc-preview");
      if (!pre) return;
      const startY = e.clientY;
      const startH = pre.getBoundingClientRect().height;
      candHandle.classList.add("active");
      document.body.classList.add("is-resizing");
      function onMove(ev) {
        pre.style.height = `${Math.max(76, Math.min(500, Math.round(startH + (ev.clientY - startY))))}px`;
      }
      function onUp() {
        candHandle.classList.remove("active");
        document.body.classList.remove("is-resizing");
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      }
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    }
  });

  $("#batch-sidebar").addEventListener("click", (e) => {
    const removeBtn = e.target.closest("[data-batch-remove]");
    if (removeBtn) {
      e.stopPropagation();
      const idx = Number(removeBtn.getAttribute("data-batch-remove"));
      if (idx >= 0 && idx < batchPreviewItems.length) {
        batchPreviewItems.splice(idx, 1);
        if (batchActiveIdx >= batchPreviewItems.length) {
          batchActiveIdx = batchPreviewItems.length - 1;
        }
        renderBatchStudio();
      }
      return;
    }
    const navItem = e.target.closest("[data-batch-select]");
    if (navItem) {
      batchActiveIdx = Number(navItem.getAttribute("data-batch-select"));
      renderBatchStudio();
    }
  });

  $("#batch-detail-pane").addEventListener("click", (e) => {
    const removeBtn = e.target.closest("[data-batch-remove]");
    if (removeBtn) {
      const idx = Number(removeBtn.getAttribute("data-batch-remove"));
      if (idx >= 0 && idx < batchPreviewItems.length) {
        batchPreviewItems.splice(idx, 1);
        if (batchActiveIdx >= batchPreviewItems.length) {
          batchActiveIdx = batchPreviewItems.length - 1;
        }
        renderBatchStudio();
      }
      return;
    }

    const tabBtn = e.target.closest("[data-batch-tab]");
    if (tabBtn) {
      batchCandTab = tabBtn.getAttribute("data-batch-tab");
      renderBatchStudio();
      return;
    }

    const item = batchPreviewItems[batchActiveIdx];
    if (!item || item._saved) return;
    const cands = item.candidates || { combined: [], covers: [], lyrics: [] };

    const useComb = e.target.closest("[data-batch-use-combined]");
    if (useComb) {
      const ci = Number(useComb.getAttribute("data-batch-use-combined"));
      const m = (cands.combined || [])[ci];
      if (!m) return;
      item.selected_cand_idx = ci;
      applyCandidateToBatchItem(item, m, "combined");
      renderBatchStudio();
      toast(t("batchSelectedCand"));
      return;
    }

    const useMeta = e.target.closest("[data-batch-use-meta]");
    if (useMeta) {
      const ci = Number(useMeta.getAttribute("data-batch-use-meta"));
      const m = (cands.combined || [])[ci];
      if (!m) return;
      applyCandidateToBatchItem(item, m, "metadata");
      renderBatchStudio();
      toast(t("applyMetaOnly"));
      return;
    }

    const useCover = e.target.closest("[data-batch-use-cover]");
    if (useCover) {
      const ci = Number(useCover.getAttribute("data-batch-use-cover"));
      const c = (cands.covers || [])[ci];
      if (!c) return;
      applyCandidateToBatchItem(item, c, "cover");
      renderBatchStudio();
      toast(t("batchCoverUpdated"));
      return;
    }

    const useLyrics = e.target.closest("[data-batch-use-lyrics]");
    if (useLyrics) {
      const ci = Number(useLyrics.getAttribute("data-batch-use-lyrics"));
      const l = (cands.lyrics || [])[ci];
      if (!l) return;
      applyCandidateToBatchItem(item, l, "lyrics");
      renderBatchStudio();
      toast(t("batchLyricsUpdated"));
    }
  });

  $("#btn-batch-prune").addEventListener("click", () => {
    batchPreviewItems = batchPreviewItems.filter((item) => item.ok && item.has_changes);
    batchActiveIdx = batchPreviewItems.length ? 0 : -1;
    renderBatchStudio();
  });

  $("#btn-batch-scrape").addEventListener("click", () => {
    const targets = getBatchTargets();
    batchPreviewItems = [];
    batchActiveIdx = -1;
    batchCandTab = "combined";
    $("#batch-target-desc").textContent =
      state.selectedPaths.size > 0
        ? t("batchTargetSelected", { n: targets.length })
        : t("batchTargetAll", { n: targets.length });
    $("#batch-progress-wrap").classList.add("hidden");
    $("#batch-progress-bar").style.width = "0%";
    $("#batch-progress-text").textContent = "";
    renderBatchStudio();
    $("#batch-modal").classList.remove("hidden");
  });

  function closeBatchModal() {
    $("#batch-modal").classList.add("hidden");
  }
  $("#btn-close-batch").addEventListener("click", closeBatchModal);
  $("#btn-cancel-batch").addEventListener("click", closeBatchModal);

  // Step 1: Scrape Preview ONLY (read-only, nothing written to disk)
  $("#btn-start-batch").addEventListener("click", async () => {
    const targets = getBatchTargets();
    if (!targets.length) return;
    const startBtn = $("#btn-start-batch");
    const commitBtn = $("#btn-commit-batch");
    startBtn.disabled = true;
    commitBtn.disabled = true;
    batchPreviewItems = [];
    batchActiveIdx = -1;
    renderBatchStudio();

    $("#batch-progress-wrap").classList.remove("hidden");
    const barEl = $("#batch-progress-bar");
    const txtEl = $("#batch-progress-text");

    const overwrite = $("#batch-overwrite").checked;
    const scrapeCover = $("#batch-cover").checked;
    const scrapeLyrics = $("#batch-lyrics").checked;
    const sources = getSelectedSources();

    for (let i = 0; i < targets.length; i++) {
      const p = targets[i];
      barEl.style.width = `${Math.round(((i + 0.3) / targets.length) * 100)}%`;
      txtEl.textContent =
        getLang() === "en"
          ? `Scraping preview ${i + 1} / ${targets.length}: ${p}`
          : `正在刮削预览 (${i + 1} / ${targets.length})：${p}`;
      try {
        const res = await api("/api/tracks/batch-preview", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            paths: [p],
            overwrite_existing: overwrite,
            scrape_cover: scrapeCover,
            scrape_lyrics: scrapeLyrics,
            sources,
          }),
        });
        const item = res.results && res.results[0];
        if (item) {
          batchPreviewItems.push(item);
          if (batchActiveIdx === -1) batchActiveIdx = 0;
        }
      } catch (err) {
        batchPreviewItems.push({ path: p, filename: p, ok: false, message: err.message });
        if (batchActiveIdx === -1) batchActiveIdx = 0;
      }
      barEl.style.width = `${Math.round(((i + 1) / targets.length) * 100)}%`;
      renderBatchStudio();
    }

    const readyCount = getReadyBatchItems().length;
    txtEl.textContent =
      getLang() === "en"
        ? `Preview complete: ${readyCount} track(s) ready. Click tracks on the left to review or switch candidates.`
        : `刮削预览完成：共 ${readyCount} 首可保存。可在左侧点击歌曲逐一核对、在下方切换候选结果或移除错误项，确认无误后再点「确认保存」。`;
    startBtn.disabled = false;
  });

  // Step 2: Commit ONLY the remaining user-confirmed items to disk
  $("#btn-commit-batch").addEventListener("click", async () => {
    const toSave = getReadyBatchItems();
    if (!toSave.length) return;
    const startBtn = $("#btn-start-batch");
    const commitBtn = $("#btn-commit-batch");
    startBtn.disabled = true;
    commitBtn.disabled = true;

    $("#batch-progress-wrap").classList.remove("hidden");
    const barEl = $("#batch-progress-bar");
    const txtEl = $("#batch-progress-text");
    const exportLrc = $("#batch-export-lrc").checked;

    let savedOk = 0;
    for (let i = 0; i < toSave.length; i++) {
      const item = toSave[i];
      const prop = item.proposed || {};
      barEl.style.width = `${Math.round(((i + 0.3) / toSave.length) * 100)}%`;
      txtEl.textContent =
        getLang() === "en"
          ? `Saving ${i + 1} / ${toSave.length}: ${item.filename || item.path}`
          : `正在写入原文件 (${i + 1} / ${toSave.length})：${item.filename || item.path}`;

      try {
        const res = await api("/api/tracks/batch-commit", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            items: [
              {
                path: item.path,
                title: prop.title,
                artist: prop.artist,
                album: prop.album,
                album_artist: prop.album_artist,
                track: prop.track,
                year: prop.year,
                genre: prop.genre,
                lyrics: prop.lyrics,
                cover_url: prop.cover_url,
                source: item.source || "",
                export_lrc: exportLrc,
              },
            ],
          }),
        });
        const r = res.results && res.results[0];
        if (r && r.ok) {
          savedOk++;
          item._saved = true;
          if (r.track) {
            updateTrackInList(r.track);
            if (state.activePath === r.track.path) renderEditor(r.track);
          }
        } else {
          item.ok = false;
          item.message = (r && r.message) || "保存失败";
        }
      } catch (err) {
        item.ok = false;
        item.message = err.message;
      }
      barEl.style.width = `${Math.round(((i + 1) / toSave.length) * 100)}%`;
      renderBatchStudio();
    }

    txtEl.textContent =
      getLang() === "en"
        ? `Saved ${savedOk} / ${toSave.length} track(s) to server.`
        : `批量保存完成：已成功写入 ${savedOk} / ${toSave.length} 首歌曲。`;
    toast(
      getLang() === "en"
        ? `Batch saved ${savedOk} / ${toSave.length}`
        : `批量保存完成：成功 ${savedOk} / ${toSave.length} 首`
    );
    startBtn.disabled = false;
  });

  // ---------------------------------------------------------------------------
  // Bottom Synced Lyrics Verification Player (Real-Time Scroll & Click-to-Seek)
  // ---------------------------------------------------------------------------

  const audioEl = $("#audio-player");
  const playBtn = $("#btn-audio-play");
  const muteBtn = $("#btn-audio-mute");
  const seekRange = $("#audio-seek");
  const volRange = $("#audio-volume");
  const liveStageEl = $("#live-lyrics-stage");
  const liveScrollEl = $("#live-lyrics-scroll");
  const toggleLiveLrcBtn = $("#btn-toggle-live-lrc");
  let isSeekingAudio = false;
  let parsedLrcLines = []; // [{ time: seconds, text: string }]
  let activeLiveLrcIdx = -1;
  let liveLrcHidden = localStorage.getItem("mts_live_lrc_hidden") === "1";

  function parseLrcLines(rawText) {
    const text = String(rawText || "").replace(/\r\n/g, "\n").trim();
    if (!text) return { lines: [], isPlain: false };

    let offsetSec = 0;
    const offsetMatch = text.match(/\[offset\s*:\s*([+-]?\d+)\s*\]/i);
    if (offsetMatch) {
      offsetSec = Number(offsetMatch[1]) / 1000;
    }

    const tsRegex = /\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]/g;
    const lines = [];
    for (const rawLine of text.split("\n")) {
      const timestamps = [];
      let match;
      tsRegex.lastIndex = 0;
      while ((match = tsRegex.exec(rawLine)) !== null) {
        const mins = Number(match[1]);
        const secs = Number(match[2]);
        let frac = 0;
        if (match[3]) {
          frac = match[3].length === 3 ? Number(match[3]) / 1000 : Number(match[3]) / 100;
        }
        timestamps.push(Math.max(0, mins * 60 + secs + frac - offsetSec));
      }
      if (!timestamps.length) continue;
      // Strip inline word-level timestamps like <00:12.34> or repeated [mm:ss.xx]
      const cleaned = rawLine
        .replace(tsRegex, "")
        .replace(/<\d{1,3}:\d{2}(?:[.:]\d{1,3})?>/g, "")
        .trim();
      if (!cleaned) continue;
      for (const ts of timestamps) {
        lines.push({ time: ts, text: cleaned });
      }
    }

    lines.sort((a, b) => a.time - b.time);
    if (lines.length) return { lines, isPlain: false };
    return { lines: [], isPlain: true };
  }

  function refreshLiveLyricsFromEditor() {
    const raw = $("#field-lyrics").value || "";
    const parsed = parseLrcLines(raw);
    parsedLrcLines = parsed.lines;
    activeLiveLrcIdx = -1;

    if (!raw.trim()) {
      liveScrollEl.innerHTML = `<div class="live-lyric-empty muted small">${escapeHtml(t("liveLyricsEmpty"))}</div>`;
      return;
    }
    if (parsed.isPlain || !parsedLrcLines.length) {
      liveScrollEl.innerHTML = `<div class="live-lyric-empty muted small">${escapeHtml(t("liveLyricsPlain"))}</div>`;
      return;
    }

    liveScrollEl.innerHTML = parsedLrcLines
      .map(
        (line, idx) =>
          `<div class="live-lyric-line" data-lrc-idx="${idx}" data-lrc-time="${line.time.toFixed(3)}">${escapeHtml(line.text)}</div>`
      )
      .join("");
    updateActiveLiveLyric(audioEl.currentTime || 0, true);
  }

  function updateActiveLiveLyric(curSec, forceScroll = false) {
    if (!parsedLrcLines.length) return;
    let idx = -1;
    for (let i = 0; i < parsedLrcLines.length; i++) {
      if (curSec + 0.15 >= parsedLrcLines[i].time) {
        idx = i;
      } else {
        break;
      }
    }
    if (idx === activeLiveLrcIdx && !forceScroll) return;

    const prev = liveScrollEl.querySelector(".live-lyric-line.active");
    if (prev) prev.classList.remove("active");
    activeLiveLrcIdx = idx;

    if (idx >= 0) {
      const curEl = liveScrollEl.querySelector(`.live-lyric-line[data-lrc-idx="${idx}"]`);
      if (curEl) {
        curEl.classList.add("active");
        const targetTop =
          curEl.offsetTop - liveScrollEl.clientHeight / 2 + curEl.clientHeight / 2;
        liveScrollEl.scrollTo({ top: Math.max(0, targetTop), behavior: forceScroll ? "auto" : "smooth" });
      }
    } else {
      liveScrollEl.scrollTo({ top: 0, behavior: "auto" });
    }
  }

  function syncLiveLyricsToggleUI() {
    liveStageEl.classList.toggle("hidden", liveLrcHidden);
    toggleLiveLrcBtn.textContent = liveLrcHidden ? t("liveLyricsShow") : t("liveLyricsHide");
  }

  function initCustomAudioPlayer() {
    const savedVol = Number(localStorage.getItem("mts_volume"));
    if (!Number.isNaN(savedVol) && savedVol >= 0 && savedVol <= 100 && localStorage.getItem("mts_volume") !== null) {
      volRange.value = String(savedVol);
      audioEl.volume = savedVol / 100;
    } else {
      audioEl.volume = 0.85;
    }

    syncLiveLyricsToggleUI();
    toggleLiveLrcBtn.addEventListener("click", () => {
      liveLrcHidden = !liveLrcHidden;
      localStorage.setItem("mts_live_lrc_hidden", liveLrcHidden ? "1" : "0");
      syncLiveLyricsToggleUI();
      if (!liveLrcHidden) updateActiveLiveLyric(audioEl.currentTime || 0, true);
    });

    // Live-parse whenever user edits lyrics directly in textarea
    $("#field-lyrics").addEventListener("input", refreshLiveLyricsFromEditor);

    // Click any live lyric line to seek & verify timing
    liveScrollEl.addEventListener("click", (e) => {
      const lineEl = e.target.closest(".live-lyric-line");
      if (!lineEl || !audioEl.src) return;
      const targetTime = Number(lineEl.getAttribute("data-lrc-time"));
      if (!Number.isNaN(targetTime)) {
        audioEl.currentTime = targetTime;
        updateActiveLiveLyric(targetTime, true);
        if (audioEl.paused) {
          audioEl.play().catch(() => {});
        }
      }
    });

    playBtn.addEventListener("click", () => {
      if (!audioEl.src) return;
      if (audioEl.paused) {
        audioEl.play().catch((err) => toast(err.message, "err"));
      } else {
        audioEl.pause();
      }
    });

    muteBtn.addEventListener("click", () => {
      audioEl.muted = !audioEl.muted;
      syncAudioPlayerUI();
    });

    volRange.addEventListener("input", () => {
      const v = Number(volRange.value);
      audioEl.volume = v / 100;
      if (v > 0 && audioEl.muted) audioEl.muted = false;
      localStorage.setItem("mts_volume", String(v));
      syncAudioPlayerUI();
    });

    seekRange.addEventListener("input", () => {
      isSeekingAudio = true;
      if (audioEl.duration && Number.isFinite(audioEl.duration)) {
        const target = (Number(seekRange.value) / 1000) * audioEl.duration;
        $("#audio-time-cur").textContent = formatDuration(target);
        updateActiveLiveLyric(target, false);
      }
    });

    seekRange.addEventListener("change", () => {
      if (audioEl.duration && Number.isFinite(audioEl.duration)) {
        const target = (Number(seekRange.value) / 1000) * audioEl.duration;
        audioEl.currentTime = target;
        updateActiveLiveLyric(target, true);
      }
      isSeekingAudio = false;
    });

    audioEl.addEventListener("play", syncAudioPlayerUI);
    audioEl.addEventListener("pause", syncAudioPlayerUI);
    audioEl.addEventListener("ended", syncAudioPlayerUI);
    audioEl.addEventListener("loadedmetadata", () => {
      if (audioEl.duration && Number.isFinite(audioEl.duration)) {
        $("#audio-time-dur").textContent = formatDuration(audioEl.duration);
      }
    });
    audioEl.addEventListener("timeupdate", () => {
      if (isSeekingAudio) return;
      const cur = audioEl.currentTime || 0;
      const dur = audioEl.duration || 0;
      $("#audio-time-cur").textContent = formatDuration(cur);
      if (dur > 0 && Number.isFinite(dur)) {
        $("#audio-time-dur").textContent = formatDuration(dur);
        seekRange.value = String(Math.round((cur / dur) * 1000));
      }
      updateActiveLiveLyric(cur, false);
    });
  }

  function syncAudioPlayerUI() {
    playBtn.textContent = audioEl.paused ? t("audioPlay") : t("audioPause");
    muteBtn.textContent = audioEl.muted || audioEl.volume === 0 ? t("audioUnmute") : t("audioMute");
    syncLiveLyricsToggleUI();
  }

  // ---------------------------------------------------------------------------
  // Bootstrap
  // ---------------------------------------------------------------------------

  applyStaticI18n();
  document.title = t("appTitle");
  applyTheme(state.theme);
  if (topbarMenu) topbarMenu.syncLabels();
  applyViewMode(state.viewMode);
  updateSortUI();
  initCustomAudioPlayer();
  syncAudioPlayerUI();
  renderSourceDropdown();
  initResizers();
  checkAuth();
})();
