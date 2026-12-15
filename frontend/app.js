(() => {
  "use strict";

  const MAX_ROWS = 600;

  const state = {
    scanData: null,
    itemByPath: new Map(),
    itemByRel: new Map(),
    selected: new Set(),
    view: "all", // all | largest | unneeded | review | duplicates | folders | history
    category: null,
    query: "",
    sort: { key: "recommended", dir: 1 },
    visible: [], // items currently rendered in file table (in order)
    activePath: null,
    lastCheckedIndex: null,
    presets: [],
    history: [],
    previewSeq: 0,
    blobUrl: null,
    scanning: false,
  };

  const $ = (id) => document.getElementById(id);
  const els = {
    body: $("body"),
    switcherBtn: $("btn-switcher"),
    switcherLabel: $("switcher-label"),
    switcherMenu: $("switcher-menu"),
    folderInput: $("folder-path-input"),
    btnBrowse: $("btn-browse"),
    btnScan: $("btn-scan"),
    search: $("search-input"),
    btnSettings: $("btn-settings"),
    settings: $("settings-popover"),
    btnApply: $("btn-apply-rescan"),
    optRecursive: $("opt-recursive"),
    optDuplicates: $("opt-duplicates"),
    optHidden: $("opt-hidden"),
    cfgInstallerAge: $("cfg-installer-age"),
    cfgArchiveAge: $("cfg-archive-age"),
    cfgLargeMb: $("cfg-large-mb"),
    cfgStaleAge: $("cfg-stale-age"),
    cfgScreenshotAge: $("cfg-screenshot-age"),
    cfgGraceDays: $("cfg-grace-days"),

    sidebar: $("sidebar"),
    categoryList: $("category-list"),
    categoriesLabel: $("categories-label"),

    emptyState: $("empty-state"),
    emptyFolders: $("empty-folders"),
    btnEmptyBrowse: $("btn-empty-browse"),
    scanningState: $("scanning-state"),
    scanningText: $("scanning-text"),
    results: $("results"),
    stripSummary: $("strip-summary"),
    btnSelectUnneeded: $("btn-select-unneeded"),
    listScroll: $("list-scroll"),
    filesTable: $("files-table"),
    tbody: $("files-tbody"),
    chkAll: $("chk-all"),
    altView: $("alt-view"),
    listEmpty: $("list-empty"),

    actionBar: $("action-bar"),
    selCount: $("sel-count"),
    selSize: $("sel-size"),
    btnClearSel: $("btn-clear-sel"),
    btnOrganize: $("btn-organize"),
    btnDelete: $("btn-delete"),

    preview: $("preview"),
    previewTitle: $("preview-title"),
    previewMeta: $("preview-meta"),
    previewStage: $("preview-stage"),
    previewNote: $("preview-note"),
    btnClosePreview: $("btn-close-preview"),
    btnPreviewSelect: $("btn-preview-select"),
    btnPreviewOpen: $("btn-preview-open"),
    btnPreviewReveal: $("btn-preview-reveal"),

    modalBackdrop: $("modal-backdrop"),
    modalTitle: $("modal-title"),
    modalBody: $("modal-body"),
    modalCancel: $("modal-cancel"),
    modalConfirm: $("modal-confirm"),
    ctxMenu: $("ctx-menu"),
    toasts: $("toasts"),
  };

  // ---------------------------------------------------------------- helpers

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let val = bytes;
    let idx = 0;
    while (val >= 1024 && idx < units.length - 1) {
      val /= 1024;
      idx++;
    }
    return idx === 0 ? `${val} B` : `${val.toFixed(1)} ${units[idx]}`;
  }

  function formatAge(days) {
    if (days < 1) return "Today";
    const d = Math.floor(days);
    if (d === 1) return "1 day";
    if (d < 180) return `${d} days`;
    const months = Math.round(days / 30.44);
    if (months < 24) return `${months} months`;
    const years = Math.floor(days / 365.25);
    return `${years} years`;
  }

  function formatAgo(days) {
    const a = formatAge(days);
    return a === "Today" ? "today" : `${a} ago`;
  }

  function plural(n, one, many) {
    return `${n.toLocaleString()} ${n === 1 ? one : many || one + "s"}`;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function baseName(p) {
    const parts = String(p).replace(/[\\/]+$/, "").split(/[\\/]/);
    return parts[parts.length - 1] || p;
  }

  function showToast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast${type === "error" ? " toast-error" : ""}`;
    el.textContent = msg;
    els.toasts.appendChild(el);
    setTimeout(() => el.remove(), type === "error" ? 6000 : 3800);
  }

  async function api(url, method = "GET", body = null) {
    const opts = { method, headers: {} };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const resp = await fetch(url, opts);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || `Request failed (${resp.status})`);
    return data;
  }

  function store(key, val) {
    try { localStorage.setItem(key, val); } catch (_) {}
  }
  function recall(key) {
    try { return localStorage.getItem(key); } catch (_) { return null; }
  }

  // Short category names for the sidebar
  const CATEGORY_SHORT = {
    "Installers & Setup": "Installers",
    "Archives & Disk Images": "Archives",
    "Temp & Partial": "Temp files",
    "Code & Data": "Code & Data",
    "Folders": "Subfolders",
  };
  const shortCat = (c) => CATEGORY_SHORT[c] || c;

  // ---------------------------------------------------------------- icons

  const ICON_PATHS = {
    file: '<path d="M4 1.75h5.2L12 4.6v9.65H4z" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/><path d="M9 1.9v2.9h2.9" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>',
    folder: '<path d="M1.75 3.5h4.2l1.4 1.5h6.9v7.5H1.75z" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>',
    image: '<rect x="2" y="2.5" width="12" height="11" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.2"/><circle cx="5.7" cy="6" r="1.1" fill="currentColor"/><path d="m2.5 12 3.6-3.4 2.4 2.1 2.2-1.9 3 2.6" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/>',
    video: '<rect x="1.75" y="3.25" width="12.5" height="9.5" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M6.6 5.9v4.2L10.2 8z" fill="currentColor"/>',
    audio: '<path d="M6 11.5V3.2l7-1.2v8.2" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/><circle cx="4.4" cy="11.6" r="1.7" fill="none" stroke="currentColor" stroke-width="1.2"/><circle cx="11.4" cy="10.3" r="1.7" fill="none" stroke="currentColor" stroke-width="1.2"/>',
    archive: '<rect x="2.5" y="1.75" width="11" height="12.5" rx="1" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M8 2v1.5M8 4.5V6M8 7v1.5" stroke="currentColor" stroke-width="1.2"/><rect x="6.8" y="9" width="2.4" height="2.6" rx=".5" fill="none" stroke="currentColor" stroke-width="1.1"/>',
    installer: '<rect x="1.75" y="2.25" width="12.5" height="11.5" rx="1.2" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M1.75 5h12.5" stroke="currentColor" stroke-width="1.2"/><path d="M8 7v4.4m-2-1.9 2 2 2-2" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    code: '<path d="m5.5 5-3 3 3 3M10.5 5l3 3-3 3" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round"/>',
    doc: '<path d="M4 1.75h5.2L12 4.6v9.65H4z" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round"/><path d="M6 8h4M6 10.3h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>',
  };

  function iconFor(item) {
    if (item.is_dir) return "folder";
    switch (item.category) {
      case "Images": return "image";
      case "Videos": return "video";
      case "Audio": return "audio";
      case "Archives & Disk Images": return "archive";
      case "Installers & Setup": return "installer";
      case "Code & Data": return "code";
      case "Documents": return "doc";
      default: return "file";
    }
  }

  function svg(name, cls = "ico ftype") {
    return `<svg class="${cls}" viewBox="0 0 16 16" aria-hidden="true">${ICON_PATHS[name] || ICON_PATHS.file}</svg>`;
  }

  // ---------------------------------------------------------------- notes

  // Turn the backend's reason strings into short, plain notes.
  function naturalReason(r) {
    let m;
    if ((m = r.match(/^Exact duplicate of (.+)$/))) return `Duplicate of ${baseName(m[1])}`;
    if (/^Temporary \/ partial download/.test(r)) return "Incomplete download";
    if (/^Empty 0-byte file/.test(r)) return "Empty file";
    if (/^Old installer/.test(r)) return "Old installer";
    if (/^Executable inside app\/project folder/.test(r)) return "Program inside an app folder";
    if (/^Old executable/.test(r)) return "Old program — may be a portable app";
    if ((m = r.match(/^Already extracted into '(.+?)'/))) return `Already extracted into ${m[1]}`;
    if (/^Old disk image/.test(r)) return "Old disk image";
    if (/^Large & stale folder/.test(r)) return "Whole folder untouched";
    if (/^Folder '.+' exists; contents not verified/.test(r)) return "Folder exists, not checked";
    if (/^Large & stale/.test(r)) return "Large & untouched";
    if (/^Old screenshot/.test(r)) return "Old screenshot";
    if (/^Log \/ crash dump/.test(r)) return "Old log file";
    if (/^Empty folder/.test(r)) return "Empty folder";
    if (/^Recent/.test(r)) return "Recent";
    if (/^No cleanup flags/.test(r)) return "";
    return r;
  }

  function noteFor(item) {
    const first = (item.reasons || []).map(naturalReason).find((x) => x);
    return first || "—";
  }

  function allNotes(item) {
    return [...new Set((item.reasons || []).map(naturalReason).filter((x) => x && x !== "Recent"))];
  }

  // ---------------------------------------------------------------- config & theme

  function readConfig() {
    return {
      installer_age_days: Number(els.cfgInstallerAge.value) || 30,
      extracted_archive_age_days: Number(els.cfgArchiveAge.value) || 7,
      large_file_mb: Number(els.cfgLargeMb.value) || 100,
      stale_file_age_days: Number(els.cfgStaleAge.value) || 90,
      screenshot_age_days: Number(els.cfgScreenshotAge.value) || 60,
      grace_period_days: Number(els.cfgGraceDays.value) >= 0 ? Number(els.cfgGraceDays.value) : 7,
      recursive: els.optRecursive.checked,
      include_duplicates: els.optDuplicates.checked,
      include_hidden: els.optHidden.checked,
    };
  }

  // Theme: "system" follows the OS; "light" / "dark" are explicit choices.
  const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
  let themeChoice = "system";

  function applyTheme(choice) {
    if (!["system", "light", "dark"].includes(choice)) choice = "system";
    themeChoice = choice;
    const dark = choice === "dark" || (choice === "system" && darkQuery.matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    document.querySelectorAll("[data-theme-choice]").forEach((b) => {
      b.classList.toggle("on", b.dataset.themeChoice === choice);
      b.setAttribute("aria-checked", String(b.dataset.themeChoice === choice));
    });
    store("fs-theme", choice);
  }

  darkQuery.addEventListener("change", () => {
    if (themeChoice === "system") applyTheme("system");
  });

  // ---------------------------------------------------------------- popovers

  function closeFloating() {
    els.switcherMenu.classList.add("hidden");
    els.switcherBtn.setAttribute("aria-expanded", "false");
    els.settings.classList.add("hidden");
    els.btnSettings.setAttribute("aria-expanded", "false");
    els.ctxMenu.classList.add("hidden");
  }

  function anyFloatingOpen() {
    return (
      !els.switcherMenu.classList.contains("hidden") ||
      !els.settings.classList.contains("hidden") ||
      !els.ctxMenu.classList.contains("hidden")
    );
  }

  function renderSwitcherMenu() {
    const rows = state.presets
      .map(
        (p) => `<button class="menu-item" role="menuitem" data-folder="${escapeHtml(p.path)}">
          <span class="mi-name">${escapeHtml(p.label)}</span>
          <span class="mi-path">${escapeHtml(p.path)}</span>
        </button>`
      )
      .join("");
    els.switcherMenu.innerHTML = `${rows}${rows ? '<div class="menu-sep"></div>' : ""}
      <button class="menu-item" role="menuitem" data-action="browse"><span class="mi-name">Browse…</span></button>`;
  }

  function updateSwitcherLabel(path) {
    if (!path) {
      els.switcherLabel.textContent = "Choose folder";
      return;
    }
    const norm = path.toLowerCase().replace(/[\\/]+$/, "");
    const preset = state.presets.find((p) => p.path.toLowerCase().replace(/[\\/]+$/, "") === norm);
    els.switcherLabel.textContent = preset ? preset.label : baseName(path);
  }

  // ---------------------------------------------------------------- presets & first launch

  async function loadPresets() {
    try {
      const data = await api("/api/presets");
      state.presets = data.presets || [];
    } catch (err) {
      showToast(err.message, "error");
    }
    renderSwitcherMenu();
    renderEmptyFolders();

    const last = recall("fs-last-folder");
    if (last) {
      els.folderInput.value = last;
    } else if (state.presets[0]) {
      els.folderInput.value = state.presets[0].path;
    }
  }

  function renderEmptyFolders() {
    const rows = [];
    const last = recall("fs-last-folder");
    const presetPaths = new Set(state.presets.map((p) => p.path.toLowerCase()));
    if (last && !presetPaths.has(last.toLowerCase())) {
      rows.push({ label: "Last used", path: last });
    }
    rows.push(...state.presets);
    els.emptyFolders.innerHTML = rows
      .map(
        (p) => `<button class="empty-row" data-folder="${escapeHtml(p.path)}">
          ${svg("folder", "ico")}
          <span class="empty-row-name">${escapeHtml(p.label)}</span>
          <span class="empty-row-path">${escapeHtml(p.path)}</span>
        </button>`
      )
      .join("");
    els.emptyFolders.classList.toggle("hidden", rows.length === 0);
  }

  async function browseFolder() {
    closeFloating();
    try {
      const data = await api("/api/browse-folder", "POST");
      if (data.path) {
        els.folderInput.value = data.path;
        runScan();
      }
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ---------------------------------------------------------------- scanning

  function setCenterState(which) {
    els.emptyState.classList.toggle("hidden", which !== "empty");
    els.scanningState.classList.toggle("hidden", which !== "scanning");
    els.results.classList.toggle("hidden", which !== "results");
  }

  async function runScan(pathOverride) {
    const path = (pathOverride ?? els.folderInput.value).trim();
    if (!path) {
      showToast("Choose a folder first.", "error");
      els.folderInput.focus();
      return;
    }
    if (state.scanning) return;
    state.scanning = true;
    closeFloating();

    els.folderInput.value = path;
    els.btnScan.disabled = true;
    els.btnScan.textContent = "Scanning…";
    els.scanningText.textContent = `Scanning ${baseName(path)}…`;
    releasePreviewMedia();
    setCenterState("scanning");

    const keepActive = state.activePath;
    try {
      const data = await api("/api/scan", "POST", { path, config: readConfig() });
      setScanData(data);
      store("fs-last-folder", data.root_path);
      els.folderInput.value = data.root_path;
      updateSwitcherLabel(data.root_path);
      setCenterState("results");
      renderAll();
      if (keepActive && state.itemByPath.has(keepActive)) {
        openPreview(keepActive);
      } else {
        closePreview();
      }
      if (data.errors && data.errors.length) {
        showToast(`${plural(data.errors.length, "item")} could not be read and were skipped.`);
      }
    } catch (err) {
      showToast(err.message, "error");
      setCenterState(state.scanData ? "results" : "empty");
    } finally {
      state.scanning = false;
      els.btnScan.disabled = false;
      els.btnScan.textContent = "Scan";
    }
  }

  function setScanData(data) {
    state.scanData = data;
    state.itemByPath = new Map(data.items.map((i) => [i.path, i]));
    state.itemByRel = new Map(data.items.map((i) => [i.rel_path, i]));
    state.selected.clear();
    state.lastCheckedIndex = null;
    if (state.category && !data.category_breakdown.some((c) => c.category === state.category)) {
      state.category = null;
    }
  }

  // ---------------------------------------------------------------- rendering

  function renderAll() {
    renderSidebar();
    renderMain();
    updateSelectionUI();
  }

  function renderSidebar() {
    const d = state.scanData;
    const s = d ? d.summary : null;
    const set = (id, val) => { $(id).textContent = val ?? ""; };
    set("count-all", s ? s.total_items.toLocaleString() : "");
    set("count-unneeded", s ? s.safe_delete_count.toLocaleString() : "");
    set("count-review", s ? s.review_count.toLocaleString() : "");
    set("count-duplicates", s ? s.duplicate_groups_count.toLocaleString() : "");
    set("count-folders", d ? (d.folders || []).length.toLocaleString() : "");

    document.querySelectorAll(".nav-item").forEach((b) => {
      const v = b.dataset.view;
      b.classList.toggle("active", v === state.view && (!!d || v === "history"));
      b.disabled = !d && v !== "history";
    });

    const cats = d ? d.category_breakdown : [];
    els.categoriesLabel.classList.toggle("hidden", cats.length === 0);
    els.categoryList.innerHTML = cats
      .map(
        (c) => `<button class="cat-item${state.category === c.category ? " active" : ""}" data-cat="${escapeHtml(c.category)}" title="${escapeHtml(c.category)} · ${plural(c.count, "item")}">
          <span class="nav-name">${escapeHtml(shortCat(c.category))}</span>
          <span class="cat-size">${formatBytes(c.size_bytes)}</span>
        </button>`
      )
      .join("");
  }

  const isFileView = (v) => v === "all" || v === "largest" || v === "unneeded" || v === "review";

  function renderMain() {
    if (state.view === "history") {
      setCenterState("results");
      renderStrip();
      renderHistory();
      return;
    }
    if (!state.scanData) {
      setCenterState("empty");
      return;
    }
    renderStrip();
    if (isFileView(state.view)) renderTable();
    else if (state.view === "duplicates") renderDuplicates();
    else if (state.view === "folders") renderFolders();
  }

  function showTable(show) {
    els.filesTable.classList.toggle("hidden", !show);
    els.altView.classList.toggle("hidden", show);
  }

  function setListEmpty(msg) {
    els.listEmpty.textContent = msg || "";
    els.listEmpty.classList.toggle("hidden", !msg);
  }

  function renderStrip() {
    const d = state.scanData;
    if (state.view === "history") {
      els.stripSummary.innerHTML = `<strong>History</strong><span class="sep">·</span>Past Recycle Bin moves and folder sorts`;
      els.btnSelectUnneeded.classList.add("hidden");
      return;
    }
    if (!d) return;
    const s = d.summary;
    let html = `<strong>${formatBytes(s.total_size_bytes)}</strong> across ${plural(s.total_items, "item")}`;
    if (s.safe_delete_bytes > 0) html += `<span class="sep">·</span>${formatBytes(s.safe_delete_bytes)} likely unneeded`;
    if (s.review_bytes > 0) html += `<span class="sep">·</span>${formatBytes(s.review_bytes)} worth a look`;
    els.stripSummary.innerHTML = html;
    els.stripSummary.title = d.root_path;

    const btn = els.btnSelectUnneeded;
    if (state.view === "duplicates") {
      const copies = d.items.filter((i) => i.duplicate_of);
      const allOn = copies.length > 0 && copies.every((i) => state.selected.has(i.path));
      btn.classList.toggle("hidden", copies.length === 0);
      btn.textContent = allOn ? "All copies selected" : `Select all copies (${formatBytes(s.duplicate_reclaimable_bytes)})`;
      btn.disabled = allOn;
      btn.dataset.action = "dups";
    } else if (state.view === "folders") {
      btn.classList.add("hidden");
    } else {
      const unneeded = d.items.filter((i) => i.tier === "safe_to_delete");
      const allOn = unneeded.length > 0 && unneeded.every((i) => state.selected.has(i.path));
      btn.classList.toggle("hidden", unneeded.length === 0);
      btn.textContent = allOn ? "All unneeded selected" : `Select unneeded (${formatBytes(s.safe_delete_bytes)})`;
      btn.disabled = allOn;
      btn.dataset.action = "unneeded";
    }
  }

  function matchesQuery(item, q) {
    if (!q) return true;
    return (
      item.rel_path.toLowerCase().includes(q) ||
      noteFor(item).toLowerCase().includes(q)
    );
  }

  function currentFileItems() {
    const d = state.scanData;
    const q = state.query;
    let items = d.items.filter((it) => {
      if (state.view === "largest" && it.is_dir) return false;
      if (state.view === "unneeded" && it.tier !== "safe_to_delete") return false;
      if (state.view === "review" && it.tier !== "review") return false;
      if (state.category && it.category !== state.category) return false;
      return matchesQuery(it, q);
    });
    const { key, dir } = state.sort;
    if (key !== "recommended") {
      items = [...items].sort((a, b) => {
        let r = 0;
        if (key === "name") r = a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" });
        else if (key === "size") r = a.size_bytes - b.size_bytes;
        else if (key === "age") r = a.age_days - b.age_days;
        return r * dir;
      });
    }
    return items;
  }

  function renderSortIndicators() {
    els.filesTable.querySelectorAll("th.sortable").forEach((th) => {
      const ind = th.querySelector(".sort-ind");
      if (state.sort.key === th.dataset.sort) {
        ind.textContent = state.sort.dir > 0 ? "▲" : "▼";
        th.setAttribute("aria-sort", state.sort.dir > 0 ? "ascending" : "descending");
      } else {
        ind.textContent = "";
        th.removeAttribute("aria-sort");
      }
    });
  }

  function rowHtml(it) {
    const checked = state.selected.has(it.path);
    const dot = it.tier === "safe_to_delete" ? "dot-red" : it.tier === "review" ? "dot-amber" : "dot-none";
    const sub = it.rel_path !== it.name ? `<span class="fpath">${escapeHtml(it.rel_path)}</span>` : "";
    const note = noteFor(it);
    const fullNotes = allNotes(it).join(" · ");
    const cls = [checked ? "is-checked" : "", state.activePath === it.path ? "is-active" : ""].join(" ").trim();
    return `<tr class="${cls}" data-path="${escapeHtml(it.path)}">
      <td class="c-check"><input type="checkbox" class="row-chk" ${checked ? "checked" : ""} aria-label="Select ${escapeHtml(it.name)}" /></td>
      <td class="c-name"><div class="name-cell"><span class="dot ${dot}"></span>${svg(iconFor(it))}<span class="name-text"><span class="fname" title="${escapeHtml(it.name)}">${escapeHtml(it.name)}</span>${sub}</span></div></td>
      <td class="c-size">${formatBytes(it.size_bytes)}</td>
      <td class="c-age">${formatAge(it.age_days)}</td>
      <td class="c-note note-cell"><span class="note-text" title="${escapeHtml(fullNotes)}">${escapeHtml(note)}</span>
        <span class="row-actions">${it.is_dir ? '<button data-act="drill">Scan inside</button>' : '<button data-act="open">Open</button>'}<button data-act="reveal">Show in folder</button></span>
      </td>
    </tr>`;
  }

  function renderTable() {
    showTable(true);
    renderSortIndicators();
    const items = currentFileItems();
    const shown = items.slice(0, MAX_ROWS);
    state.visible = shown;

    if (items.length === 0) {
      els.tbody.innerHTML = "";
      els.chkAll.checked = false;
      els.chkAll.indeterminate = false;
      let msg = "Nothing here.";
      if (state.query) msg = `No files match “${state.query}”.`;
      else if (state.view === "unneeded") msg = "Nothing looks unneeded. Nice and tidy.";
      else if (state.view === "review") msg = "Nothing needs a second look.";
      setListEmpty(msg);
      return;
    }
    setListEmpty("");

    let html = shown.map(rowHtml).join("");
    if (items.length > MAX_ROWS) {
      html += `<tr class="more-row"><td colspan="5">Showing the first ${MAX_ROWS.toLocaleString()} of ${items.length.toLocaleString()}. Filter or pick a category to narrow it down.</td></tr>`;
    }
    els.tbody.innerHTML = html;
    updateHeaderCheckbox();
  }

  function updateHeaderCheckbox() {
    const n = state.visible.filter((i) => state.selected.has(i.path)).length;
    els.chkAll.checked = n > 0 && n === state.visible.length;
    els.chkAll.indeterminate = n > 0 && n < state.visible.length;
  }

  function renderDuplicates() {
    showTable(false);
    state.visible = [];
    const d = state.scanData;
    const q = state.query;
    let groups = d.duplicate_groups || [];
    if (q) {
      groups = groups.filter(
        (g) => g.canonical_rel_path.toLowerCase().includes(q) || g.duplicates.some((r) => r.toLowerCase().includes(q))
      );
    }
    if (state.category) {
      groups = groups.filter((g) => state.itemByPath.get(g.canonical_path)?.category === state.category);
    }

    if (!d.duplicate_groups || d.duplicate_groups.length === 0) {
      els.altView.innerHTML = "";
      setListEmpty(els.optDuplicates.checked ? "No duplicate files found." : "Duplicate finding is turned off in settings.");
      return;
    }
    if (groups.length === 0) {
      els.altView.innerHTML = "";
      setListEmpty("No duplicates match the filter.");
      return;
    }
    setListEmpty("");

    els.altView.innerHTML = groups
      .map((g) => {
        const copies = g.duplicates
          .map((rel) => {
            const it = state.itemByRel.get(rel);
            if (!it) return "";
            const on = state.selected.has(it.path);
            return `<div class="group-line" data-path="${escapeHtml(it.path)}">
              <input type="checkbox" class="dup-chk" ${on ? "checked" : ""} aria-label="Select copy ${escapeHtml(rel)}" />
              <span class="gl-path clickable" data-preview="${escapeHtml(it.path)}" title="${escapeHtml(rel)}">${escapeHtml(rel)}</span>
              <span class="gl-tag">${formatAge(it.age_days)}</span>
            </div>`;
          })
          .join("");
        return `<div class="group">
          <div class="group-head">
            <span class="group-title" title="${escapeHtml(g.canonical_rel_path)}">${escapeHtml(baseName(g.canonical_rel_path))}</span>
            <span class="group-meta">${formatBytes(g.size_bytes)} each<span class="sep"> · </span>${plural(g.duplicate_count, "copy", "copies")}<span class="sep"> · </span>frees ${formatBytes(g.reclaimable_bytes)}</span>
          </div>
          <div class="group-line is-keep">
            <span class="gl-spacer"></span>
            <span class="gl-path clickable" data-preview="${escapeHtml(g.canonical_path)}" title="${escapeHtml(g.canonical_rel_path)}">${escapeHtml(g.canonical_rel_path)}</span>
            <span class="gl-tag">Original — kept</span>
          </div>
          ${copies}
        </div>`;
      })
      .join("");
  }

  function renderFolders() {
    showTable(false);
    state.visible = [];
    const d = state.scanData;
    const q = state.query;
    let folders = [...(d.folders || [])].sort((a, b) => b.size_bytes - a.size_bytes);
    if (q) folders = folders.filter((f) => f.rel_path.toLowerCase().includes(q));

    if (folders.length === 0) {
      els.altView.innerHTML = "";
      setListEmpty(q ? "No folders match the filter." : "This folder has no subfolders.");
      return;
    }
    setListEmpty("");
    const max = Math.max(1, folders[0].size_bytes);
    const shown = folders.slice(0, 400);
    els.altView.innerHTML =
      `<div class="alt-head"><span>Biggest first. Click a folder to scan inside it.</span></div>` +
      shown
        .map(
          (f) => `<div class="folder-row" data-drill="${escapeHtml(f.path)}" title="${escapeHtml(f.rel_path)}">
            <div class="fr-name">${svg("folder")}<span>${escapeHtml(f.rel_path)}</span></div>
            <div class="fr-bar"><i style="width:${Math.max(1, (f.size_bytes / max) * 100).toFixed(1)}%"></i></div>
            <div class="fr-size">${formatBytes(f.size_bytes)}</div>
            <div class="fr-count">${plural(f.file_count, "file")}</div>
          </div>`
        )
        .join("");
  }

  async function renderHistory() {
    showTable(false);
    state.visible = [];
    els.altView.innerHTML = "";
    setListEmpty("Loading…");
    try {
      const data = await api("/api/history");
      state.history = data.records || [];
    } catch (err) {
      setListEmpty("Couldn't load history.");
      showToast(err.message, "error");
      return;
    }
    if (state.view !== "history") return;

    const q = state.query;
    const records = state.history.filter(
      (r) => !q || r.root_path.toLowerCase().includes(q) || (r.items || []).some((i) => (i.rel_path || "").toLowerCase().includes(q))
    );
    if (records.length === 0) {
      setListEmpty(q ? "No history matches the filter." : "Nothing cleaned up yet.");
      return;
    }
    setListEmpty("");
    els.altView.innerHTML = records
      .map((r) => {
        const when = new Date(r.timestamp * 1000);
        const whenText = when.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }) +
          ", " + when.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
        const isBin = r.action === "recycle_bin";
        const title = isBin
          ? `Moved ${plural(r.count, "item")} to the Recycle Bin`
          : `Sorted ${plural(r.count, "file")} into folders`;
        const names = (r.items || []).slice(0, 5).map((i) => i.rel_path || i.name || "").join(", ");
        const more = (r.items || []).length > 5 ? ` and ${(r.items.length - 5).toLocaleString()} more` : "";
        const freed = isBin && r.reclaimed_bytes ? `${formatBytes(r.reclaimed_bytes)} freed · ` : "";
        return `<div class="history-item">
          <div class="history-top"><span class="history-title">${title}</span><span class="history-when">${escapeHtml(whenText)}</span></div>
          <div class="history-sub">${freed}${escapeHtml(r.root_path)}</div>
          <div class="history-sub">${escapeHtml(names)}${more}</div>
        </div>`;
      })
      .join("");
  }

  // ---------------------------------------------------------------- selection

  function selectedItems() {
    return [...state.selected].map((p) => state.itemByPath.get(p)).filter(Boolean);
  }

  function updateSelectionUI() {
    const items = selectedItems();
    const bytes = items.reduce((a, i) => a + i.size_bytes, 0);
    const open = items.length > 0 && !!state.scanData;
    els.actionBar.classList.toggle("open", open);
    els.actionBar.setAttribute("aria-hidden", String(!open));
    els.selCount.textContent = `${items.length.toLocaleString()} selected`;
    els.selSize.textContent = formatBytes(bytes);
    updatePreviewSelectButton();
    if (state.scanData && state.view !== "history") renderStrip();
  }

  function setSelected(path, on) {
    if (on) state.selected.add(path);
    else state.selected.delete(path);
    const row = els.tbody.querySelector(`tr[data-path="${CSS.escape(path)}"]`);
    if (row) {
      row.classList.toggle("is-checked", on);
      const chk = row.querySelector(".row-chk");
      if (chk) chk.checked = on;
    }
    els.altView.querySelectorAll(`.group-line[data-path="${CSS.escape(path)}"] .dup-chk`).forEach((c) => (c.checked = on));
  }

  function afterSelectionChange() {
    updateHeaderCheckbox();
    updateSelectionUI();
  }

  function selectMany(items, on = true) {
    items.forEach((i) => setSelected(i.path, on));
    afterSelectionChange();
  }

  function clearSelection() {
    [...state.selected].forEach((p) => setSelected(p, false));
    afterSelectionChange();
  }

  // ---------------------------------------------------------------- preview

  function releasePreviewMedia() {
    els.previewStage.querySelectorAll("video, audio").forEach((m) => {
      try {
        m.pause();
        m.removeAttribute("src");
        m.load();
      } catch (_) {}
    });
    if (state.blobUrl) {
      URL.revokeObjectURL(state.blobUrl);
      state.blobUrl = null;
    }
  }

  function setActiveRow(path) {
    els.tbody.querySelectorAll("tr.is-active").forEach((r) => r.classList.remove("is-active"));
    if (!path) return;
    const row = els.tbody.querySelector(`tr[data-path="${CSS.escape(path)}"]`);
    if (row) row.classList.add("is-active");
  }

  function closePreview() {
    state.previewSeq++;
    releasePreviewMedia();
    state.activePath = null;
    els.preview.classList.add("hidden");
    els.body.classList.remove("with-preview");
    setActiveRow(null);
  }

  function updatePreviewSelectButton() {
    if (!state.activePath) return;
    const on = state.selected.has(state.activePath);
    els.btnPreviewSelect.textContent = on ? "Selected" : "Select";
    els.btnPreviewSelect.classList.toggle("is-on", on);
  }

  function stageMessage(html) {
    els.previewStage.innerHTML = `<div class="stage-msg">${html}</div>`;
  }

  async function openPreview(path) {
    const item = state.itemByPath.get(path);
    if (!item) return;

    const seq = ++state.previewSeq;
    releasePreviewMedia();
    state.activePath = path;
    setActiveRow(path);
    els.preview.classList.remove("hidden");
    els.body.classList.add("with-preview");

    els.previewTitle.textContent = item.name;
    els.previewTitle.title = item.rel_path;
    const metaParts = [escapeHtml(shortCat(item.category)), formatBytes(item.size_bytes), formatAgo(item.age_days)];
    els.previewMeta.innerHTML = metaParts.join('<span class="sep">·</span>');

    const notes = allNotes(item);
    const pathLine = item.rel_path !== item.name ? `<div><span class="pn-label">In</span>${escapeHtml(item.rel_path.slice(0, item.rel_path.length - item.name.length).replace(/[\\/]$/, ""))}</div>` : "";
    if (notes.length || pathLine) {
      els.previewNote.innerHTML = (notes.length ? `<div><span class="pn-label">Note</span>${escapeHtml(notes.join(" · "))}</div>` : "") + pathLine;
      els.previewNote.classList.remove("hidden");
    } else {
      els.previewNote.classList.add("hidden");
    }

    els.btnPreviewOpen.textContent = item.is_dir ? "Scan inside" : "Open file";
    updatePreviewSelectButton();

    if (item.is_dir) {
      els.previewStage.innerHTML = `${svg("folder", "stage-glyph")}
        <div class="stage-msg"><strong>${plural(item.child_file_count, "file")}</strong>, ${plural(item.child_dir_count, "folder")}<br/>${formatBytes(item.size_bytes)} in total</div>`;
      return;
    }

    if (item.size_bytes === 0) {
      els.previewStage.innerHTML = `${svg(iconFor(item), "stage-glyph")}<div class="stage-msg">This file is empty (0 bytes).</div>`;
      return;
    }

    stageMessage("Loading preview…");
    const qs = `root_path=${encodeURIComponent(state.scanData.root_path)}&path=${encodeURIComponent(item.path)}`;

    try {
      const info = await api(`/api/preview/info?${qs}`);
      if (seq !== state.previewSeq) return;
      const mediaUrl = `/api/preview/media?${qs}&t=${Date.now()}`;

      if (info.kind === "image") {
        els.previewStage.innerHTML = `<img class="stage-img" src="${mediaUrl}" alt="${escapeHtml(item.name)}" />`;
        return;
      }
      if (info.kind === "video") {
        els.previewStage.innerHTML = `<video class="stage-video" controls preload="metadata" src="${mediaUrl}"></video>
          ${info.browser_playable ? "" : `<div class="stage-caption">If it doesn't play, use Open file.</div>`}`;
        return;
      }
      if (info.kind === "audio") {
        els.previewStage.innerHTML = `<div class="stage-audio">${svg("audio", "stage-glyph")}
          <audio controls preload="metadata" src="${mediaUrl}"></audio>
          ${info.browser_playable ? "" : `<div class="stage-caption">If it doesn't play, use Open file.</div>`}</div>`;
        return;
      }
      if (info.kind === "pdf" || info.kind === "word" || info.kind === "ppt") {
        const unit = info.kind === "ppt" ? "Slide" : "Page";
        stageMessage(`Rendering ${unit.toLowerCase()} 1…`);
        const resp = await fetch(`/api/preview/first-page?${qs}`);
        if (seq !== state.previewSeq) return;
        if (!resp.ok) {
          const e = await resp.json().catch(() => ({}));
          throw new Error(e.detail || "Couldn't render this document.");
        }
        const blob = await resp.blob();
        if (seq !== state.previewSeq) return;
        state.blobUrl = URL.createObjectURL(blob);
        const pages = resp.headers.get("X-Page-Count");
        els.previewStage.innerHTML = `<img class="stage-page" src="${state.blobUrl}" alt="${escapeHtml(item.name)}, ${unit.toLowerCase()} 1" />
          <div class="stage-caption">${unit} 1${pages ? ` of ${Number(pages).toLocaleString()}` : ""}</div>`;
        return;
      }
      if (info.kind === "text" && info.text_snippet !== null && info.text_snippet !== undefined) {
        els.previewStage.innerHTML = `<pre class="stage-text">${escapeHtml(info.text_snippet)}${info.truncated ? "\n\n…" : ""}</pre>`;
        return;
      }
      els.previewStage.innerHTML = `${svg(iconFor(item), "stage-glyph")}
        <div class="stage-msg">No preview for ${escapeHtml(item.extension || "this file type")} files.<br/>Use Open file to view it.</div>`;
    } catch (err) {
      if (seq !== state.previewSeq) return;
      stageMessage(`<span class="stage-error">Preview unavailable</span><br/>${escapeHtml(err.message)}`);
    }
  }

  // ---------------------------------------------------------------- file actions

  async function revealPath(path) {
    try {
      await api("/api/reveal", "POST", { path });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function openFile(path) {
    if (!state.scanData) return;
    try {
      await api("/api/open-file", "POST", { root_path: state.scanData.root_path, path });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function drillInto(path) {
    state.category = null;
    if (!isFileView(state.view)) state.view = "all";
    runScan(path);
  }

  // ---------------------------------------------------------------- modal

  let modalOpen = false;
  function openModal({ title, bodyHtml, confirmText, danger = true, onConfirm }) {
    closeFloating();
    modalOpen = true;
    els.modalTitle.textContent = title;
    els.modalBody.innerHTML = bodyHtml;
    els.modalConfirm.textContent = confirmText;
    els.modalConfirm.className = `btn ${danger ? "btn-danger" : "btn-primary"}`;
    els.modalBackdrop.classList.remove("hidden");
    setTimeout(() => els.modalConfirm.focus(), 0);

    const close = () => {
      modalOpen = false;
      els.modalBackdrop.classList.add("hidden");
      els.modalConfirm.onclick = null;
    };
    els.modalCancel.onclick = close;
    els.modalBackdrop.onclick = (e) => { if (e.target === els.modalBackdrop) close(); };
    els.modalConfirm.onclick = async () => {
      els.modalConfirm.disabled = true;
      try {
        await onConfirm();
        close();
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        els.modalConfirm.disabled = false;
      }
    };
    openModal.close = close;
  }

  function listRows(rows) {
    const shown = rows.slice(0, 60);
    return `<div class="modal-list">${shown
      .map(([a, b]) => `<div class="modal-list-row"><span title="${escapeHtml(a)}">${escapeHtml(a)}</span><span>${escapeHtml(b)}</span></div>`)
      .join("")}${rows.length > 60 ? `<div class="modal-list-row"><span>and ${(rows.length - 60).toLocaleString()} more</span><span></span></div>` : ""}</div>`;
  }

  function promptDelete() {
    const items = selectedItems();
    if (!state.scanData || items.length === 0) return;
    const bytes = items.reduce((a, i) => a + i.size_bytes, 0);
    openModal({
      title: `Move ${plural(items.length, "item")} to the Recycle Bin?`,
      confirmText: "Move to Recycle Bin",
      bodyHtml: `<p>This frees <strong>${formatBytes(bytes)}</strong>. You can restore anything from the Recycle Bin until you empty it.</p>
        ${listRows(items.map((i) => [i.rel_path, formatBytes(i.size_bytes)]))}`,
      onConfirm: async () => {
        releasePreviewMedia();
        const res = await api("/api/delete", "POST", {
          root_path: state.scanData.root_path,
          paths: items.map((i) => i.path),
        });
        showToast(`Moved ${plural(res.deleted_count, "item")} to the Recycle Bin. ${formatBytes(res.reclaimed_bytes)} freed.`);
        if (res.failed && res.failed.length) {
          showToast(`${plural(res.failed.length, "item")} couldn't be moved. They may be open in another app.`, "error");
        }
        await runScan(state.scanData.root_path);
      },
    });
  }

  async function promptOrganize() {
    if (!state.scanData || state.selected.size === 0) return;
    const items = selectedItems().map((i) => ({ path: i.path, category: i.category }));
    try {
      const plan = await api("/api/organize/preview", "POST", { root_path: state.scanData.root_path, items });
      if (plan.move_count === 0) {
        showToast("Only loose files at the top of the folder can be sorted. None of the selected ones qualify.", "error");
        return;
      }
      const skipped = plan.skipped_count > 0
        ? ` ${plural(plan.skipped_count, "item")} will be left where ${plan.skipped_count === 1 ? "it is" : "they are"} (folders, temp files, or files already in a subfolder).`
        : "";
      openModal({
        title: `Sort ${plural(plan.move_count, "file")} into folders?`,
        confirmText: `Sort ${plural(plan.move_count, "file")}`,
        danger: false,
        bodyHtml: `<p>Files move into folders like <strong>_Documents</strong> and <strong>_Images</strong> inside this folder. Nothing is overwritten.${skipped}</p>
          ${listRows(plan.moves.map((m) => [m.name, `→ ${m.rel_dst}`]))}`,
        onConfirm: async () => {
          releasePreviewMedia();
          const res = await api("/api/organize/execute", "POST", { root_path: state.scanData.root_path, items });
          showToast(`Sorted ${plural(res.moved_count, "file")} into folders.`);
          await runScan(state.scanData.root_path);
        },
      });
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  // ---------------------------------------------------------------- context menu

  function showContextMenu(x, y, item) {
    const on = state.selected.has(item.path);
    const entries = [
      ["preview", "Preview"],
      ["toggle", on ? "Unselect" : "Select"],
      item.is_dir ? ["drill", "Scan inside"] : ["open", "Open"],
      ["reveal", "Show in folder"],
    ];
    els.ctxMenu.innerHTML = entries
      .map(([act, label]) => `<button class="menu-item" role="menuitem" data-act="${act}"><span class="mi-name">${label}</span></button>`)
      .join("");
    els.ctxMenu.dataset.path = item.path;
    els.ctxMenu.classList.remove("hidden");
    const rect = els.ctxMenu.getBoundingClientRect();
    els.ctxMenu.style.left = `${Math.min(x, window.innerWidth - rect.width - 8)}px`;
    els.ctxMenu.style.top = `${Math.min(y, window.innerHeight - rect.height - 8)}px`;
  }

  // ---------------------------------------------------------------- view switching

  function setView(view) {
    // "Largest" is the normal list sorted by size; put the user's own sort back when leaving it.
    if (view === "largest") {
      if (!state.prevSort) state.prevSort = state.sort;
      state.sort = { key: "size", dir: -1 };
    } else if (state.prevSort) {
      state.sort = state.prevSort;
      state.prevSort = null;
    }
    state.view = view;
    if (!isFileView(view) && view !== "duplicates") state.category = null;
    state.lastCheckedIndex = null;
    els.listScroll.scrollTop = 0;
    renderSidebar();
    renderMain();
    updateSelectionUI();
  }

  function setCategory(cat) {
    state.category = state.category === cat ? null : cat;
    if (!isFileView(state.view)) state.view = "all";
    state.lastCheckedIndex = null;
    els.listScroll.scrollTop = 0;
    renderSidebar();
    renderMain();
  }

  // ---------------------------------------------------------------- events

  // Toolbar
  els.btnScan.addEventListener("click", () => runScan());
  els.btnBrowse.addEventListener("click", browseFolder);
  els.btnEmptyBrowse.addEventListener("click", browseFolder);
  els.folderInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") runScan();
  });

  els.switcherBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    const willOpen = els.switcherMenu.classList.contains("hidden");
    closeFloating();
    if (willOpen) {
      els.switcherMenu.classList.remove("hidden");
      els.switcherBtn.setAttribute("aria-expanded", "true");
    }
  });
  els.switcherMenu.addEventListener("click", (e) => {
    const b = e.target.closest(".menu-item");
    if (!b) return;
    closeFloating();
    if (b.dataset.action === "browse") browseFolder();
    else if (b.dataset.folder) {
      state.category = null;
      runScan(b.dataset.folder);
    }
  });
  els.emptyFolders.addEventListener("click", (e) => {
    const b = e.target.closest("[data-folder]");
    if (b) runScan(b.dataset.folder);
  });

  els.btnSettings.addEventListener("click", (e) => {
    e.stopPropagation();
    const willOpen = els.settings.classList.contains("hidden");
    closeFloating();
    if (willOpen) {
      els.settings.classList.remove("hidden");
      els.btnSettings.setAttribute("aria-expanded", "true");
    }
  });
  els.settings.addEventListener("click", (e) => {
    e.stopPropagation();
    const t = e.target.closest("[data-theme-choice]");
    if (t) applyTheme(t.dataset.themeChoice);
  });
  els.btnApply.addEventListener("click", () => {
    closeFloating();
    if (els.folderInput.value.trim()) runScan();
  });

  let searchTimer = null;
  els.search.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.query = els.search.value.trim().toLowerCase();
      state.lastCheckedIndex = null;
      if (state.scanData || state.view === "history") renderMain();
    }, 90);
  });
  els.search.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && els.search.value) {
      e.stopPropagation();
      els.search.value = "";
      state.query = "";
      renderMain();
    } else if (e.key === "ArrowDown" && state.visible.length) {
      e.preventDefault();
      els.search.blur();
      moveActive(1);
    }
  });

  document.addEventListener("click", (e) => {
    if (!e.target.closest(".switcher") && !e.target.closest(".settings-wrap") && !e.target.closest("#ctx-menu")) {
      closeFloating();
    }
  });

  // Sidebar
  els.sidebar.addEventListener("click", (e) => {
    const nav = e.target.closest(".nav-item");
    if (nav && !nav.disabled) {
      if (state.category && nav.dataset.view === state.view) state.category = null;
      setView(nav.dataset.view);
      return;
    }
    const cat = e.target.closest(".cat-item");
    if (cat) setCategory(cat.dataset.cat);
  });

  // Strip
  els.btnSelectUnneeded.addEventListener("click", () => {
    if (!state.scanData) return;
    if (els.btnSelectUnneeded.dataset.action === "dups") {
      selectMany(state.scanData.items.filter((i) => i.duplicate_of));
    } else {
      selectMany(state.scanData.items.filter((i) => i.tier === "safe_to_delete"));
    }
  });

  // Table header
  els.filesTable.querySelector("thead").addEventListener("click", (e) => {
    const th = e.target.closest("th.sortable");
    if (!th) return;
    const key = th.dataset.sort;
    const defaultDir = key === "name" ? 1 : -1;
    if (state.sort.key !== key) state.sort = { key, dir: defaultDir };
    else if (state.sort.dir === defaultDir) state.sort = { key, dir: -defaultDir };
    else state.sort = { key: "recommended", dir: 1 };
    state.lastCheckedIndex = null;
    renderTable();
  });

  els.chkAll.addEventListener("change", () => {
    selectMany(state.visible, els.chkAll.checked);
  });

  // Table body
  els.tbody.addEventListener("click", (e) => {
    const row = e.target.closest("tr[data-path]");
    if (!row) return;
    const path = row.dataset.path;
    const item = state.itemByPath.get(path);
    if (!item) return;

    const chk = e.target.closest(".row-chk");
    if (chk) {
      const idx = state.visible.findIndex((i) => i.path === path);
      if (e.shiftKey && state.lastCheckedIndex !== null && idx >= 0) {
        const [a, b] = [Math.min(idx, state.lastCheckedIndex), Math.max(idx, state.lastCheckedIndex)];
        state.visible.slice(a, b + 1).forEach((i) => setSelected(i.path, chk.checked));
      } else {
        setSelected(path, chk.checked);
      }
      state.lastCheckedIndex = idx;
      afterSelectionChange();
      return;
    }

    const act = e.target.closest(".row-actions button");
    if (act) {
      const a = act.dataset.act;
      if (a === "open") openFile(path);
      else if (a === "reveal") revealPath(path);
      else if (a === "drill") drillInto(path);
      return;
    }

    if (e.target.closest(".c-check")) {
      // Clicking around the checkbox toggles it
      setSelected(path, !state.selected.has(path));
      state.lastCheckedIndex = state.visible.findIndex((i) => i.path === path);
      afterSelectionChange();
      return;
    }
    openPreview(path);
  });

  els.tbody.addEventListener("dblclick", (e) => {
    const row = e.target.closest("tr[data-path]");
    if (!row || e.target.closest(".c-check, .row-actions")) return;
    const item = state.itemByPath.get(row.dataset.path);
    if (!item) return;
    if (item.is_dir) drillInto(item.path);
    else openFile(item.path);
  });

  els.tbody.addEventListener("contextmenu", (e) => {
    const row = e.target.closest("tr[data-path]");
    if (!row) return;
    const item = state.itemByPath.get(row.dataset.path);
    if (!item) return;
    e.preventDefault();
    closeFloating();
    showContextMenu(e.clientX, e.clientY, item);
  });

  els.ctxMenu.addEventListener("click", (e) => {
    const b = e.target.closest(".menu-item");
    if (!b) return;
    const path = els.ctxMenu.dataset.path;
    closeFloating();
    const act = b.dataset.act;
    if (act === "preview") openPreview(path);
    else if (act === "toggle") { setSelected(path, !state.selected.has(path)); afterSelectionChange(); }
    else if (act === "open") openFile(path);
    else if (act === "reveal") revealPath(path);
    else if (act === "drill") drillInto(path);
  });

  // Alt views
  els.altView.addEventListener("click", (e) => {
    const chk = e.target.closest(".dup-chk");
    if (chk) {
      const line = chk.closest(".group-line");
      setSelected(line.dataset.path, chk.checked);
      afterSelectionChange();
      return;
    }
    const prev = e.target.closest("[data-preview]");
    if (prev) {
      openPreview(prev.dataset.preview);
      return;
    }
    const drill = e.target.closest("[data-drill]");
    if (drill) drillInto(drill.dataset.drill);
  });

  // Action bar
  els.btnClearSel.addEventListener("click", clearSelection);
  els.btnDelete.addEventListener("click", promptDelete);
  els.btnOrganize.addEventListener("click", promptOrganize);

  // Preview
  els.btnClosePreview.addEventListener("click", closePreview);
  els.btnPreviewSelect.addEventListener("click", () => {
    if (!state.activePath) return;
    setSelected(state.activePath, !state.selected.has(state.activePath));
    afterSelectionChange();
  });
  els.btnPreviewOpen.addEventListener("click", () => {
    if (!state.activePath) return;
    const item = state.itemByPath.get(state.activePath);
    if (item && item.is_dir) drillInto(item.path);
    else openFile(state.activePath);
  });
  els.btnPreviewReveal.addEventListener("click", () => {
    if (state.activePath) revealPath(state.activePath);
  });

  // Keyboard
  function moveActive(delta) {
    if (!state.visible.length) return;
    let idx = state.visible.findIndex((i) => i.path === state.activePath);
    idx = idx < 0 ? (delta > 0 ? 0 : state.visible.length - 1) : Math.min(state.visible.length - 1, Math.max(0, idx + delta));
    const item = state.visible[idx];
    openPreview(item.path);
    const row = els.tbody.querySelector(`tr[data-path="${CSS.escape(item.path)}"]`);
    if (row) row.scrollIntoView({ block: "nearest" });
  }

  function typingTarget(el) {
    return el && (el.tagName === "INPUT" && el.type !== "checkbox" || el.tagName === "TEXTAREA" || el.isContentEditable);
  }

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      els.search.focus();
      els.search.select();
      return;
    }
    if (e.key === "Escape") {
      if (modalOpen) { openModal.close?.(); return; }
      if (anyFloatingOpen()) { closeFloating(); return; }
      if (document.activeElement === els.search || document.activeElement === els.folderInput) {
        document.activeElement.blur();
        return;
      }
      if (state.activePath) { closePreview(); return; }
      return;
    }
    if (modalOpen || typingTarget(document.activeElement)) return;
    if (!isFileView(state.view) || !state.scanData) return;

    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      moveActive(e.key === "ArrowDown" ? 1 : -1);
    } else if (e.key === " " && state.activePath) {
      e.preventDefault();
      setSelected(state.activePath, !state.selected.has(state.activePath));
      afterSelectionChange();
    } else if (e.key === "Enter" && state.activePath) {
      const item = state.itemByPath.get(state.activePath);
      if (item && item.is_dir) drillInto(item.path);
      else if (item) openFile(item.path);
    } else if (e.key === "Delete" && state.selected.size > 0) {
      promptDelete();
    }
  });

  window.addEventListener("blur", () => els.ctxMenu.classList.add("hidden"));

  // ---------------------------------------------------------------- init

  api("/api/version").then((v) => { $("app-version").textContent = `Sapu PC v${v.version}`; }).catch(() => {});
  const updBtn = $("btn-update");
  const updMsg = $("update-msg");
  updBtn.addEventListener("click", async () => {
    if (updBtn.dataset.mode === "open") {
      api("/api/open-releases", "POST").catch((e) => showToast(e.message, "error"));
      return;
    }
    updBtn.disabled = true;
    updMsg.textContent = "Checking…";
    try {
      const r = await api("/api/update-check");
      if (r.newer) {
        updMsg.textContent = `v${r.latest} is out.`;
        updBtn.textContent = "Download";
        updBtn.dataset.mode = "open";
      } else {
        updMsg.textContent = "You're up to date.";
      }
    } catch (e) {
      updMsg.textContent = e.message;
    }
    updBtn.disabled = false;
  });
  applyTheme(recall("fs-theme") || "system");
  document.getElementById("btn-theme").addEventListener("click", () => {
    applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
  });
  renderSidebar();
  setCenterState("empty");
  loadPresets();
})();
