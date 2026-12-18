/* Головна сторінка: омнібокс, фільтри-«чіпи», список і карта результатів, bottom sheet. */
"use strict";

(function () {
  // Центр Львівської області для початкового вигляду карти
  const DEFAULT_VIEW = { center: [49.55, 24.0], zoom: 8 };
  const MIN_QUERY = 2;
  const MAX_SUGGESTIONS = 6;
  const RADII = [1, 3, 5, 10, 20, 50, 100];
  // Три основні види з іконками; решта — у «Ще»
  const MAIN_TYPES = [
    { code: "repair", label: "СТО", icon: "wrench" },
    { code: "tyres", label: "Шиномонтаж", icon: "tyre" },
    { code: "car_wash", label: "Автомийка", icon: "drop" },
  ];

  const $ = (id) => document.getElementById(id);
  const ui = {
    app: $("app"), geoMsg: $("geo-msg"), geoLink: $("geo-link"),
    omni: $("omnibox"), omniClear: $("omnibox-clear"), sug: $("suggestions"),
    menuBtn: $("menu-btn"), menu: $("menu"),
    originInfo: $("origin-info"), originText: $("origin-text"), originClear: $("origin-clear"),
    openNow: $("open-now"), radiusChip: $("radius-chip"), radiusLabel: $("radius-label"),
    radiusMenu: $("radius-menu"), radiusNote: $("radius-note"),
    typeChips: $("type-chips"), moreBtn: $("more-btn"), moreLabel: $("more-label"),
    morePanel: $("more-panel"), typeFilters: $("type-filters"), limitGroup: $("limit-group"),
    warning: $("warning"), warningText: $("warning-text"),
    statusLine: $("status-line"), stateBox: $("state-box"), results: $("results"),
    sheet: $("sheet"), handle: $("sheet-handle"), chipsRow: $("chips"),
    help: $("geo-help"), helpDialog: document.querySelector("#geo-help .dialog"), helpLead: $("geo-help-lead"),
    helpSteps: $("geo-help-steps"), helpRetry: $("geo-help-retry"), helpPlace: $("geo-help-place"),
    helpClose: $("geo-help-close"),
  };
  ui.geoBtn = $("geo-btn");   // кругла кнопка (FAB) — переноситься в кут карти
  ui.body = $("sheet-body");
  ui.listView = $("list-view");
  // Панель опису сервісу (ФВ-22, v1.9)
  const dv = {
    root: $("details"), scroll: $("details-scroll"), back: $("details-back"), close: $("details-close"),
    badge: $("details-badge"), title: $("details-title"), whereLine: $("details-where-line"), where: $("details-where"),
    skeleton: $("details-skeleton"), error: $("details-error"), errorText: $("details-error-text"), retry: $("details-retry"),
    content: $("details-content"), status: $("details-status"), distance: $("details-distance"),
    userLine: $("details-user-line"), added: $("details-added"),
    route: $("details-route"), routeOsm: $("details-route-osm"), call: $("details-call"), site: $("details-site"),
    share: $("details-share"), hours: $("details-hours"), types: $("details-types"), phone: $("details-phone"),
    website: $("details-website"), updated: $("details-updated"), openPage: $("details-open-page"),
  };

  const state = {
    origin: null,            // { lat, lon, label, source }
    types: new Set(),        // коди обраних видів послуг
    radius: "10",
    limit: "20",
    openNow: false,
    textQuery: "",           // активний запит текстового пошуку (СВ-5); "" — режим «поблизу»
    settlements: [],         // [{ s, key, sub }]
    allTypes: [],            // довідник видів послуг (для форми додавання)
  };

  const mobileMq = window.matchMedia("(max-width: 768px)");
  const reducedMq = window.matchMedia("(prefers-reduced-motion: reduce)");

  // ---------- Карта ----------
  const map = L.map("map", { zoomControl: false })
    .setView(DEFAULT_VIEW.center, DEFAULT_VIEW.zoom);
  const baseMap = createBaseMap(map);
  map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener noreferrer">Leaflet</a> · ' +
      '<a href="https://www.geonames.org/" target="_blank" rel="noopener noreferrer">GeoNames</a>');
  L.control.zoom({ position: "bottomright", zoomInTitle: "Збільшити", zoomOutTitle: "Зменшити" }).addTo(map);

  // Кругла кнопка «Моє місцезнаходження» над кнопками масштабу
  const GeoControl = L.Control.extend({
    options: { position: "bottomright" },
    onAdd() {
      const btn = $("geo-btn");   // елемент уже є в розмітці; Leaflet переносить його в кут карти
      L.DomEvent.disableClickPropagation(btn);
      return btn;
    },
  });
  new GeoControl().addTo(map);
  addMapTypeControl(map, baseMap);   // кнопка «Схема / Супутник» (ФВ-29) — над кнопкою геолокації

  const resultsLayer = L.layerGroup().addTo(map);
  const detailsLayer = L.layerGroup().addTo(map);   // тимчасовий маркер сервісу з відкритою панеллю опису, якого немає у видачі
  let originMarker = null;
  const markersById = new Map();   // id сервісу -> L.marker
  const badgesById = new Map();    // id сервісу -> елемент бейджа маркера
  const cardsById = new Map();     // id сервісу -> <li>
  let activeId = null;

  map.on("click", (e) => {
    closeSuggestions(); closeRadiusMenu(); closeMenu();
    if (add.picking) { placePin(e.latlng); return; }   // режим вибору місця для нового сервісу (ФВ-27)
    setOrigin({
      lat: roundCoord(e.latlng.lat), lon: roundCoord(e.latlng.lng),
      label: "Точка на карті", source: "map",
    });
  });

  // Кнопка закриття popup: українська назва замість англійської «Close popup»
  map.on("popupopen", (e) => {
    const node = e.popup.getElement();
    const btn = node && node.querySelector(".leaflet-popup-close-button");
    if (btn) { btn.setAttribute("aria-label", "Закрити"); btn.title = "Закрити"; }
  });

  // Координати нового сервісу — адреса бізнесу, а не персональні дані: лишаємо 5-6 знаків (НФВ-10 стосується лише точки пошуку).
  function round6(v) { return Math.round(v * 1e6) / 1e6; }

  function fitOptions() {
    if (mobileMq.matches) {
      const sheetPx = Math.min(ui.sheet.offsetHeight, ui.app.clientHeight * 0.5);
      return { paddingTopLeft: [24, 90], paddingBottomRight: [24, sheetPx + 24], maxZoom: 15 };
    }
    return { paddingTopLeft: [440, 40], paddingBottomRight: [72, 40], maxZoom: 15 };
  }

  // ---------- Bottom sheet (мобільний) ----------
  const SHEET_ORDER = ["peek", "half", "full"];
  let sheetState = "peek";

  function sheetHeights() {
    const h = ui.app.clientHeight;
    return { peek: 150, half: Math.round(h * 0.5), full: Math.max(200, h - 80) };
  }
  function setSheetHeight(px) {
    ui.sheet.style.height = px + "px";
    ui.app.style.setProperty("--sheet-h", px + "px");
  }
  function applySheet(name) {
    sheetState = name;
    ui.sheet.dataset.state = name;
    ui.handle.setAttribute("aria-expanded", String(name !== "peek"));
    if (mobileMq.matches) {
      setSheetHeight(sheetHeights()[name]);
    } else {
      ui.sheet.style.height = "";
      ui.app.style.setProperty("--sheet-h", "0px");
    }
  }
  function cycleSheet() {
    applySheet(SHEET_ORDER[(SHEET_ORDER.indexOf(sheetState) + 1) % SHEET_ORDER.length]);
  }

  let drag = null;
  ui.handle.addEventListener("pointerdown", (e) => {
    if (!mobileMq.matches || (e.pointerType === "mouse" && e.button !== 0)) return;
    drag = { startY: e.clientY, startH: ui.sheet.offsetHeight, moved: false, id: e.pointerId };
    ui.handle.setPointerCapture(e.pointerId);
    ui.sheet.classList.add("dragging");
  });
  ui.handle.addEventListener("pointermove", (e) => {
    if (!drag || e.pointerId !== drag.id) return;
    const dy = drag.startY - e.clientY;
    if (Math.abs(dy) > 6) drag.moved = true;
    if (!drag.moved) return;
    const hs = sheetHeights();
    setSheetHeight(Math.min(hs.full, Math.max(hs.peek, drag.startH + dy)));
  });
  function endDrag(e) {
    if (!drag || e.pointerId !== drag.id) return;
    const wasDrag = drag.moved;
    drag = null;
    ui.sheet.classList.remove("dragging");
    if (!wasDrag) { cycleSheet(); return; }
    const hs = sheetHeights();
    const h = ui.sheet.offsetHeight;
    let best = "peek";
    for (const name of SHEET_ORDER) if (Math.abs(hs[name] - h) < Math.abs(hs[best] - h)) best = name;
    applySheet(best);
  }
  ui.handle.addEventListener("pointerup", endDrag);
  ui.handle.addEventListener("pointercancel", endDrag);
  // Клавіатура: Enter/Space (click з detail 0) циклічно змінює стан; стрілки — крок вгору/вниз
  ui.handle.addEventListener("click", (e) => { if (e.detail === 0) cycleSheet(); });
  ui.handle.addEventListener("keydown", (e) => {
    const i = SHEET_ORDER.indexOf(sheetState);
    if (e.key === "ArrowUp" && i < 2) { e.preventDefault(); applySheet(SHEET_ORDER[i + 1]); }
    if (e.key === "ArrowDown" && i > 0) { e.preventDefault(); applySheet(SHEET_ORDER[i - 1]); }
  });
  mobileMq.addEventListener("change", () => applySheet(sheetState));
  window.addEventListener("resize", () => applySheet(sheetState));
  applySheet("peek");

  // ---------- Точка пошуку ----------
  function setOrigin(rawOrigin, options = {}) {
    // НФВ-10: усі точки пошуку (геолокація, клік, населений пункт, збережена) округлюються до ≈100 м до збереження й запитів
    const origin = Object.assign({}, rawOrigin, { lat: roundCoord(rawOrigin.lat), lon: roundCoord(rawOrigin.lon) });
    state.origin = origin;
    Store.write(ORIGIN_KEY, origin);
    drawOrigin(options.noPan);
    renderOriginLine();
    scheduleSearch(options.restoring ? 0 : 250);
  }

  function renderOriginLine() {
    const o = state.origin;
    ui.originText.replaceChildren();
    if (o) {
      ui.originText.append("Від: ", el("strong", "", o.label));
    } else {
      ui.originText.textContent = "Точку пошуку не обрано";
    }
    ui.originClear.hidden = !o;
    ui.geoLink.hidden = !!o;
  }

  function clearOrigin() {
    state.origin = null;
    Store.remove(ORIGIN_KEY);   // НФВ-10: ✕ повністю стирає збережену точку пошуку з localStorage
    if (originMarker) originMarker.remove();
    originMarker = null;
    renderOriginLine();
    if (state.textQuery) {
      scheduleSearch(0);
    } else {
      if (controller) controller.abort();
      controller = null;
      clearTimeout(timer);
      clearResults();
      hideWarning();
      setStatus("Оберіть точку пошуку, щоб побачити найближчі автосервіси.", "idle");
    }
  }
  ui.originClear.addEventListener("click", clearOrigin);

  function drawOrigin(noPan) {
    const o = state.origin;
    if (originMarker) originMarker.remove();
    const dot = el("div", "origin-dot");
    dot.append(el("span", "halo"), el("span", "dot"));
    const icon = L.divIcon({ className: "origin-marker", html: dot, iconSize: [20, 20], iconAnchor: [10, 10] });
    originMarker = L.marker([o.lat, o.lon], { icon, keyboard: false, zIndexOffset: 1000 }).addTo(map);
    const tip = o.source === "geo" ? "Ви тут" : o.label;
    originMarker.bindTooltip(el("span", "", tip), {
      permanent: true, direction: "top", offset: [0, -12], className: "origin-label",
    });
    if (!noPan) map.panTo([o.lat, o.lon]);
  }

  // ---------- Геолокація (ФВ-16) ----------
  let geoTimer = null;
  function showGeoMessage(text, ms = 15000) {
    clearTimeout(geoTimer);
    ui.geoMsg.hidden = !text;
    ui.geoMsg.textContent = text || "";
    if (text) geoTimer = setTimeout(() => showGeoMessage(""), ms);
  }
  ui.geoMsg.addEventListener("click", () => showGeoMessage(""));

  function setGeoBusy(busy) {
    for (const b of [ui.geoBtn, ui.geoLink]) {
      b.disabled = busy;
      b.classList.toggle("busy", busy);
    }
    ui.geoBtn.title = busy ? "Визначаємо…" : "Моє місцезнаходження";
  }

  // Діалог-підказка «Як дозволити доступ до місцезнаходження» (role=dialog; Esc закриває; фокус повертається на кнопку)
  const HELP_TEXT = {
    insecure: "Геолокація працює лише на https:// або localhost. Відкрийте захищене посилання (див. README) або оберіть населений пункт.",
    denied: "Доступ до місцезнаходження заборонено для цього сайту. Дозвольте його в налаштуваннях браузера й системи (кроки нижче).",
    deniedAgain: "Доступ до місцезнаходження все ще заборонено. Змініть налаштування сайту за кроками нижче, перезавантажте сторінку й спробуйте знову.",
  };
  let helpReturnFocus = null;

  function detectPlatform() {
    const ua = navigator.userAgent || "";
    if (/iPhone|iPad|iPod/i.test(ua)) return "ios";
    if (/Android/i.test(ua)) return "android";
    return "desktop";
  }

  function openGeoHelp(kind) {
    helpReturnFocus = document.activeElement && document.activeElement !== document.body ? document.activeElement : ui.geoBtn;
    ui.helpLead.textContent = HELP_TEXT[kind];
    const insecure = kind === "insecure";
    ui.helpSteps.hidden = insecure;
    ui.helpRetry.hidden = insecure;
    const platform = detectPlatform();
    for (const d of ui.helpSteps.querySelectorAll("details")) d.open = d.dataset.platform === platform;
    ui.help.hidden = false;
    ui.helpDialog.focus();
  }

  function closeGeoHelp(restoreFocus = true) {
    if (ui.help.hidden) return;
    ui.help.hidden = true;
    const target = helpReturnFocus && document.contains(helpReturnFocus) && !helpReturnFocus.hidden && !helpReturnFocus.disabled
      ? helpReturnFocus : ui.geoBtn;
    helpReturnFocus = null;
    if (restoreFocus) target.focus();
  }

  ui.helpClose.addEventListener("click", () => closeGeoHelp());
  ui.help.addEventListener("mousedown", (e) => { if (e.target === ui.help) closeGeoHelp(); });
  ui.help.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeGeoHelp(); return; }
    if (e.key !== "Tab") return;   // проста «пастка» фокуса всередині діалогу
    const focusable = [...ui.helpDialog.querySelectorAll("button, summary, a[href]")].filter((n) => n.offsetParent !== null);
    if (!focusable.length) return;
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === ui.helpDialog)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
  ui.helpRetry.addEventListener("click", () => { closeGeoHelp(false); locate(true); });
  ui.helpPlace.addEventListener("click", () => { closeGeoHelp(false); helpReturnFocus = null; ui.omni.focus(); });

  /** Стан дозволу на геолокацію: "granted" | "prompt" | "denied" | null (невідомо). */
  async function permissionState() {
    try {
      if (navigator.permissions && navigator.permissions.query) {
        return (await navigator.permissions.query({ name: "geolocation" })).state;
      }
    } catch (_) { /* Permissions API недоступне для geolocation */ }
    return null;
  }

  async function locate(again) {
    showGeoMessage("");
    if (!window.isSecureContext) {
      openGeoHelp("insecure");
      return;
    }
    if (!("geolocation" in navigator)) {
      showGeoMessage("Ваш браузер не підтримує визначення місцезнаходження. Оберіть населений пункт зі списку або клацніть на карті.");
      return;
    }
    setGeoBusy(true);
    if ((await permissionState()) === "denied") {
      setGeoBusy(false);
      openGeoHelp(again === true ? "deniedAgain" : "denied");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setGeoBusy(false);
        setOrigin({
          lat: roundCoord(pos.coords.latitude), lon: roundCoord(pos.coords.longitude),
          label: "Ваше місцезнаходження", source: "geo",
        });
      },
      (err) => {
        setGeoBusy(false);
        if (err.code === 1) { openGeoHelp(again === true ? "deniedAgain" : "denied"); return; }
        if (err.code === 3) {
          showGeoMessage("Час очікування визначення місцезнаходження вичерпано. Натисніть кнопку ще раз або оберіть населений пункт зі списку.");
          return;
        }
        showGeoMessage("Не вдалося визначити місцезнаходження: увімкніть служби розташування (GPS) та Wi‑Fi на пристрої й повторіть спробу, або оберіть населений пункт зі списку чи клацніть на карті.");
      },
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 }
    );
  }
  ui.geoBtn.addEventListener("click", () => locate());
  ui.geoLink.addEventListener("click", () => locate());

  // ---------- Довідник населених пунктів ----------
  async function loadSettlements() {
    try {
      const list = await Api.settlements();
      const counts = new Map();
      for (const s of list) counts.set(s.name + "|" + s.kind, (counts.get(s.name + "|" + s.kind) || 0) + 1);
      state.settlements = list.map((s) => {
        const dup = counts.get(s.name + "|" + s.kind) > 1;
        return {
          s, lower: s.name.toLowerCase(),
          sub: s.kind + (dup ? " (" + s.lat.toFixed(2) + ", " + s.lon.toFixed(2) + ")" : ""),
        };
      });
    } catch (_) {
      showGeoMessage("Не вдалося завантажити список населених пунктів.");
    }
  }

  function matchSettlements(text) {
    const q = text.toLowerCase();
    const starts = [], contains = [];
    for (const item of state.settlements) {
      const i = item.lower.indexOf(q);
      if (i === 0) starts.push(item); else if (i > 0) contains.push(item);
    }
    return starts.concat(contains).slice(0, MAX_SUGGESTIONS);
  }

  // ---------- Омнібокс і підказки ----------
  const sg = { options: [], active: -1 };

  function closeSuggestions() {
    ui.sug.hidden = true;
    ui.omni.setAttribute("aria-expanded", "false");
    ui.omni.removeAttribute("aria-activedescendant");
    sg.active = -1;
  }

  function addOption(className, iconName, mainText, subText, action) {
    const li = el("li", "sg-option " + className);
    li.id = "sg-" + sg.options.length;
    li.setAttribute("role", "option");
    li.setAttribute("aria-selected", "false");
    li.append(svgIcon(iconName), el("span", "sg-main", mainText));
    if (subText) li.appendChild(el("span", "sg-sub", subText));
    li.addEventListener("mousedown", (e) => e.preventDefault());   // зберігаємо фокус у полі
    li.addEventListener("click", () => chooseOption(action));
    ui.sug.appendChild(li);
    sg.options.push({ li, action });
  }

  function renderSuggestions() {
    const text = ui.omni.value.trim();
    ui.sug.replaceChildren();
    sg.options = [];
    sg.active = -1;
    ui.omni.removeAttribute("aria-activedescendant");
    if (!text) { closeSuggestions(); return; }

    const matches = matchSettlements(text);
    if (matches.length) {
      const head = el("li", "sg-group", "Населені пункти");
      head.setAttribute("role", "presentation");
      ui.sug.appendChild(head);
      for (const m of matches) addOption("sg-place", "pin", m.s.name, m.sub, { type: "place", s: m.s });
    }
    if (text.length >= MIN_QUERY) {
      addOption("sg-search", "search", "Шукати сервіси «" + text + "»", "", { type: "text", q: text });
    }
    ui.sug.hidden = sg.options.length === 0;
    ui.omni.setAttribute("aria-expanded", String(!ui.sug.hidden));
  }

  function setActive(index) {
    if (sg.active >= 0 && sg.options[sg.active]) {
      sg.options[sg.active].li.classList.remove("active");
      sg.options[sg.active].li.setAttribute("aria-selected", "false");
    }
    sg.active = index;
    if (index >= 0 && sg.options[index]) {
      const { li } = sg.options[index];
      li.classList.add("active");
      li.setAttribute("aria-selected", "true");
      ui.omni.setAttribute("aria-activedescendant", li.id);
      li.scrollIntoView({ block: "nearest" });
    } else {
      ui.omni.removeAttribute("aria-activedescendant");
    }
  }

  function chooseOption(action) {
    closeSuggestions();
    if (action.type === "place") {
      ui.omni.value = "";
      ui.omniClear.hidden = true;
      exitTextMode(false);
      setOrigin({ lat: action.s.lat, lon: action.s.lon, label: action.s.name, source: "settlement" });
    } else {
      commitTextSearch(action.q);
    }
  }

  ui.omni.addEventListener("input", () => {
    const empty = ui.omni.value.trim() === "";
    ui.omniClear.hidden = ui.omni.value === "";
    if (empty) exitTextMode(true);
    renderSuggestions();
  });
  ui.omni.addEventListener("focus", () => { if (ui.omni.value.trim()) renderSuggestions(); });
  ui.omni.addEventListener("blur", closeSuggestions);
  ui.omni.addEventListener("keydown", (e) => {
    const n = sg.options.length;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (ui.sug.hidden) renderSuggestions();
      if (!sg.options.length) return;
      e.preventDefault();
      const dir = e.key === "ArrowDown" ? 1 : -1;
      setActive(sg.active < 0 ? (dir === 1 ? 0 : n - 1) : (sg.active + dir + n) % n);
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (sg.active >= 0 && sg.options[sg.active]) {
        chooseOption(sg.options[sg.active].action);
      } else if (ui.omni.value.trim().length >= MIN_QUERY) {
        closeSuggestions();
        commitTextSearch(ui.omni.value.trim());
      }
    } else if (e.key === "Escape") {
      if (!ui.sug.hidden) { e.preventDefault(); closeSuggestions(); }
      else if (ui.omni.value) { e.preventDefault(); clearOmnibox(); }
    }
  });
  function clearOmnibox() {
    ui.omni.value = "";
    ui.omniClear.hidden = true;
    closeSuggestions();
    exitTextMode(true);
  }
  ui.omniClear.addEventListener("click", () => { clearOmnibox(); ui.omni.focus(); });

  // ---------- Меню «Про проєкт / API» ----------
  function closeMenu() {
    ui.menu.hidden = true;
    ui.menuBtn.setAttribute("aria-expanded", "false");
  }
  ui.menuBtn.addEventListener("click", () => {
    const open = ui.menu.hidden;
    ui.menu.hidden = !open;
    ui.menuBtn.setAttribute("aria-expanded", String(open));
  });
  ui.menu.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeMenu(); ui.menuBtn.focus(); } });

  // ---------- Режим текстового пошуку (СВ-5, ФВ-10). Запит не зберігається в localStorage. ----------
  function applyMode() {
    const text = state.textQuery !== "";
    ui.radiusChip.disabled = text;
    ui.radiusChip.title = text ? "Радіус не застосовується під час пошуку за назвою" : "Радіус пошуку";
    ui.radiusNote.hidden = !text;
    if (text) closeRadiusMenu();
  }

  function commitTextSearch(q) {
    state.textQuery = q;
    applyMode();
    scheduleSearch(0);
  }

  /** Вихід із текстового режиму; refresh — оновити результати «поблизу». */
  function exitTextMode(refresh) {
    if (!state.textQuery) return;
    state.textQuery = "";
    applyMode();
    if (controller) controller.abort();
    controller = null;
    ui.results.removeAttribute("aria-busy");
    hideWarning();
    if (!refresh) return;
    if (state.origin) {
      scheduleSearch(0);
    } else {
      clearTimeout(timer);
      clearResults();
      setStatus("Оберіть точку пошуку, щоб побачити найближчі автосервіси.", "idle");
    }
  }

  function haversineKm(lat1, lon1, lat2, lon2) {
    const rad = Math.PI / 180;
    const dLat = (lat2 - lat1) * rad, dLon = (lon2 - lon1) * rad;
    const a = Math.sin(dLat / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dLon / 2) ** 2;
    return 6371.0088 * 2 * Math.asin(Math.min(1, Math.sqrt(a)));
  }

  // ---------- Чіпи фільтрів ----------
  const chipsByCode = new Map();   // код -> [button]

  function persistFilters() {
    Store.write(FILTERS_KEY, {
      types: [...state.types], radius: state.radius, limit: state.limit, openNow: state.openNow,
    });
  }
  function onFiltersChanged() {
    persistFilters();
    updateMoreLabel();
    scheduleSearch(250);
  }

  function setPressed(btn, on) { btn.setAttribute("aria-pressed", String(on)); }

  ui.openNow.addEventListener("click", () => {
    state.openNow = !state.openNow;
    setPressed(ui.openNow, state.openNow);
    onFiltersChanged();
  });

  function typeChip(code, label, iconName, count) {
    const btn = el("button", "chip");
    btn.type = "button";
    btn.dataset.code = code;
    if (iconName) btn.appendChild(svgIcon(iconName));
    btn.appendChild(el("span", "", count === undefined ? label : label + " (" + count + ")"));
    setPressed(btn, state.types.has(code));
    btn.addEventListener("click", () => {
      if (state.types.has(code)) state.types.delete(code); else state.types.add(code);
      for (const b of chipsByCode.get(code)) setPressed(b, state.types.has(code));
      onFiltersChanged();
    });
    if (!chipsByCode.has(code)) chipsByCode.set(code, []);
    chipsByCode.get(code).push(btn);
    return btn;
  }

  async function loadTypes() {
    try {
      const types = await Api.serviceTypes();
      state.allTypes = types;
      const byCode = new Map(types.map((t) => [t.code, t]));
      for (const m of MAIN_TYPES) {
        if (byCode.has(m.code)) ui.typeChips.appendChild(typeChip(m.code, m.label, m.icon));
      }
      const main = new Set(MAIN_TYPES.map((m) => m.code));
      for (const t of types) {
        if (!main.has(t.code)) ui.typeFilters.appendChild(typeChip(t.code, t.name, null, t.count));
      }
    } catch (_) {
      ui.typeFilters.textContent = "Не вдалося завантажити види послуг.";
    }
    updateMoreLabel();
  }

  function updateMoreLabel() {
    const main = new Set(MAIN_TYPES.map((m) => m.code));
    const extra = [...state.types].filter((c) => !main.has(c)).length;
    ui.moreLabel.textContent = extra ? "Ще (" + extra + ")" : "Ще";
  }

  ui.moreBtn.addEventListener("click", () => {
    const open = ui.morePanel.hidden;
    ui.morePanel.hidden = !open;
    ui.moreBtn.setAttribute("aria-expanded", String(open));
  });

  for (const btn of ui.limitGroup.querySelectorAll("[data-limit]")) {
    btn.addEventListener("click", () => {
      state.limit = btn.dataset.limit;
      syncLimitChips();
      onFiltersChanged();
    });
  }
  function syncLimitChips() {
    for (const b of ui.limitGroup.querySelectorAll("[data-limit]")) setPressed(b, b.dataset.limit === state.limit);
  }

  // Радіус: чіп із меню
  function renderRadiusLabel() { ui.radiusLabel.textContent = state.radius + " км"; }

  for (const r of RADII) {
    const item = el("button", "popmenu-item", r + " км");
    item.type = "button";
    item.dataset.value = String(r);
    item.setAttribute("role", "menuitemradio");
    item.addEventListener("click", () => {
      state.radius = String(r);
      renderRadiusLabel();
      closeRadiusMenu();
      ui.radiusChip.focus();
      onFiltersChanged();
    });
    ui.radiusMenu.appendChild(item);
  }
  function radiusItems() { return [...ui.radiusMenu.querySelectorAll(".popmenu-item")]; }

  function openRadiusMenu() {
    if (ui.radiusChip.disabled) return;
    for (const it of radiusItems()) it.setAttribute("aria-checked", String(it.dataset.value === state.radius));
    ui.radiusMenu.hidden = false;
    const rect = ui.radiusChip.getBoundingClientRect();
    const appRect = ui.app.getBoundingClientRect();
    const menuH = ui.radiusMenu.offsetHeight, menuW = ui.radiusMenu.offsetWidth;
    const below = appRect.bottom - rect.bottom > menuH + 12;
    const top = below ? rect.bottom + 6 : Math.max(8, rect.top - menuH - 6);
    const left = Math.min(Math.max(8, rect.left), appRect.right - menuW - 8);
    ui.radiusMenu.style.top = (top - appRect.top) + "px";
    ui.radiusMenu.style.left = (left - appRect.left) + "px";
    ui.radiusChip.setAttribute("aria-expanded", "true");
    const current = radiusItems().find((it) => it.dataset.value === state.radius);
    (current || radiusItems()[0]).focus();
  }
  function closeRadiusMenu() {
    ui.radiusMenu.hidden = true;
    ui.radiusChip.setAttribute("aria-expanded", "false");
  }
  ui.radiusChip.addEventListener("click", () => { if (ui.radiusMenu.hidden) openRadiusMenu(); else closeRadiusMenu(); });
  ui.radiusMenu.addEventListener("keydown", (e) => {
    const items = radiusItems();
    const i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    else if (e.key === "Escape") { e.preventDefault(); closeRadiusMenu(); ui.radiusChip.focus(); }
    else if (e.key === "Tab") closeRadiusMenu();
  });

  // Меню радіуса прив'язане до позиції чіпа — закриваємо його при прокручуванні рядка чіпів і зміні розміру
  ui.chipsRow.addEventListener("scroll", closeRadiusMenu, { passive: true });
  window.addEventListener("resize", closeRadiusMenu);

  document.addEventListener("click", (e) => {
    if (!ui.radiusMenu.hidden && !ui.radiusMenu.contains(e.target) && !ui.radiusChip.contains(e.target)) closeRadiusMenu();
    if (!ui.menu.hidden && !ui.menu.contains(e.target) && !ui.menuBtn.contains(e.target)) closeMenu();
  });

  function restoreFilters() {
    const f = Store.read(FILTERS_KEY) || {};
    if (f.radius && RADII.map(String).includes(String(f.radius))) state.radius = String(f.radius);
    if (f.limit && ["20", "50"].includes(String(f.limit))) state.limit = String(f.limit);
    state.openNow = f.openNow === true;
    state.types = new Set(Array.isArray(f.types) ? f.types.filter((c) => typeof c === "string") : []);
    setPressed(ui.openNow, state.openNow);
    renderRadiusLabel();
    syncLimitChips();
  }

  // ---------- Пошук ----------
  let timer = null;
  let controller = null;

  function scheduleSearch(delay) {
    clearTimeout(timer);
    timer = setTimeout(runSearch, delay);
  }

  function beginLoading() {
    setStatus("Шукаємо…", "info");
    ui.results.setAttribute("aria-busy", "true");
    ui.stateBox.hidden = true;
    const skeletons = [];
    for (let i = 0; i < 3; i++) {
      const li = el("li", "card skeleton");
      li.setAttribute("aria-hidden", "true");
      li.append(el("span", "sk sk-circle"), (() => {
        const body = el("div", "card-body");
        body.append(el("span", "sk sk-line w60"), el("span", "sk sk-line w40"), el("span", "sk sk-line w80"));
        return body;
      })());
      skeletons.push(li);
    }
    ui.results.replaceChildren(...skeletons);
  }

  async function runSearch() {
    const q = state.textQuery;
    if (!q && !state.origin) return;
    if (controller) controller.abort();
    controller = new AbortController();
    const { signal } = controller;
    beginLoading();
    try {
      if (q) {
        const data = await Api.searchText({ q, types: [...state.types].join(","), per_page: 50 }, signal);
        renderTextResults(q, data);
      } else {
        const data = await Api.nearest({
          lat: state.origin.lat, lon: state.origin.lon,
          radius_km: state.radius, limit: state.limit,
          types: [...state.types].join(","),
          open_now: state.openNow ? "true" : "",
        }, signal);
        renderResults(data);
      }
      afterSearch();
    } catch (err) {
      if (err.name === "AbortError") return;   // застарілий запит
      clearResults();
      hideWarning();
      setStatus("Не вдалося отримати результати: " + err.message + ". Спробуйте ще раз.", "error");
      afterSearch();
    } finally {
      if (controller && controller.signal === signal) ui.results.removeAttribute("aria-busy");
    }
  }

  function afterSearch() {
    syncDetailsMarker();
  }

  function setStatus(text, kind) {
    ui.statusLine.textContent = text;
    ui.statusLine.classList.toggle("error", kind === "error");
    const boxes = {
      idle: ["search", "Введіть місто чи назву сервісу, клацніть на карті або натисніть «Моє місцезнаходження»."],
      empty: ["search", "Спробуйте збільшити радіус або змінити фільтри."],
      error: ["alert", "Перевірте з'єднання та повторіть спробу."],
    };
    const box = boxes[kind];
    ui.stateBox.replaceChildren();
    ui.stateBox.hidden = !box;
    ui.stateBox.className = "state-box" + (kind === "error" ? " error" : "");
    if (!box) return;
    ui.stateBox.append(el("span", "state-ico"), el("p", "state-hint", box[1]));
    ui.stateBox.firstChild.appendChild(svgIcon(box[0]));
    if (kind === "error") {
      const retry = el("button", "text-btn", "Спробувати ще раз");
      retry.type = "button";
      retry.addEventListener("click", () => scheduleSearch(0));
      ui.stateBox.appendChild(retry);
    }
    if (kind === "empty") {
      const addLink = el("button", "text-btn", "Не знайшли сервіс? Додайте його");
      addLink.type = "button";
      addLink.id = "add-empty-btn";
      addLink.addEventListener("click", () => startAdd(addLink));
      ui.stateBox.appendChild(addLink);
    }
  }

  function showWarning(text) {
    ui.warning.hidden = false;
    ui.warningText.textContent = text;
  }
  function hideWarning() { ui.warning.hidden = true; }

  function clearResults() {
    ui.results.replaceChildren();
    resultsLayer.clearLayers();
    markersById.clear();
    badgesById.clear();
    cardsById.clear();
    activeId = null;
  }

  function pluralServices(n) {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return "автосервіс";
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return "автосервіси";
    return "автосервісів";
  }

  function renderResults(data) {
    clearResults();
    if (data.in_region === false) {
      showWarning("Обрана точка поза межами Львівської області. Пошук виконано, але дані охоплюють лише цю область.");
    } else {
      hideWarning();
    }

    if (data.count === 0) {
      setStatus("Нічого не знайдено — збільште радіус або змініть фільтри.", "empty");
      if (!details.open) map.setView([state.origin.lat, state.origin.lon], Math.max(map.getZoom(), 9));
      return;
    }
    setStatus("Знайдено: " + data.count + " " + pluralServices(data.count) + " у радіусі " + data.radius_km + " км", "info");

    const bounds = L.latLngBounds([[state.origin.lat, state.origin.lon]]);
    for (const item of data.items) {
      addResult(item);
      bounds.extend([item.lat, item.lon]);
    }
    if (!details.open) map.fitBounds(bounds, fitOptions());
  }

  function renderTextResults(q, data) {
    clearResults();
    hideWarning();
    let items = data.items.slice();
    const onlyOpen = state.openNow;
    if (onlyOpen) items = items.filter((i) => i.open_status === "open");
    if (state.origin) {
      for (const i of items) i.distance_km = haversineKm(state.origin.lat, state.origin.lon, i.lat, i.lon);
      items.sort((a, b) => a.distance_km - b.distance_km);
    }
    const suffix = onlyOpen ? " (лише відчинені зараз)" : "";
    if (items.length === 0) {
      setStatus("Нічого не знайдено за запитом «" + q + "»" + suffix, "empty");
      return;
    }
    setStatus("Знайдено за запитом «" + q + "»: " + data.total + " (показано " + items.length + ")" + suffix, "info");
    const bounds = L.latLngBounds([]);
    if (state.origin) bounds.extend([state.origin.lat, state.origin.lon]);
    for (const item of items) {
      addResult(item);
      bounds.extend([item.lat, item.lon]);
    }
    if (!details.open) map.fitBounds(bounds, fitOptions());
  }

  /** Маркер-бейдж + картка для одного сервісу (спільно для обох режимів). */
  function addResult(item) {
    const badge = badgeElement(item.open_status, primaryIcon(item.types), "marker");
    const icon = L.divIcon({
      className: "svc-marker", html: badge, iconSize: [32, 32], iconAnchor: [16, 16], popupAnchor: [0, -18],
    });
    const marker = L.marker([item.lat, item.lon], { icon, keyboard: true }).addTo(resultsLayer);
    marker.bindTooltip(el("span", "", item.name), { direction: "top", offset: [0, -18], className: "svc-tip" });
    marker.bindPopup(buildPopup(item), {
      className: "svc-popup", minWidth: 240, maxWidth: 300, closeButton: true,
      autoPanPaddingTopLeft: mobileMq.matches ? [20, 90] : [440, 20],
    });
    marker.on("click", () => { if (!details.open) highlight(item.id, { scrollCard: true, openPopup: false }); });
    const markerEl = marker.getElement();
    if (markerEl) {
      markerEl.setAttribute("role", "button");
      markerEl.setAttribute("aria-label", item.name);
    }
    markersById.set(item.id, marker);
    badgesById.set(item.id, badge);
    const card = buildCard(item);
    cardsById.set(item.id, card);
    ui.results.appendChild(card);
  }

  function userBadge() { return el("span", "user-badge", "Додано користувачем"); }

  function hasDistance(item) { return typeof item.distance_km === "number"; }

  function statusSpan(status) {
    const known = STATUS_TEXT[status] ? status : "unknown";
    return el("span", "st-text st-" + known, STATUS_TEXT[known]);
  }

  function buildCard(item) {
    const li = el("li", "card");
    li.dataset.id = String(item.id);
    li.tabIndex = 0;
    li.appendChild(badgeElement(item.open_status, primaryIcon(item.types), "card-ico"));

    const body = el("div", "card-body");
    const title = el("h3");
    const link = el("a", "", item.name);
    link.href = "/service/" + encodeURIComponent(item.id);
    link.addEventListener("click", (e) => interceptOpen(e, item, link));
    title.appendChild(link);
    body.appendChild(title);

    const meta = el("p", "card-meta");
    meta.appendChild(statusSpan(item.open_status));
    if (hasDistance(item)) meta.append(" · ", el("span", "distance", formatKm(item.distance_km)));
    body.appendChild(meta);

    const where = [item.settlement, item.address].filter(Boolean).join(", ");
    if (where) body.appendChild(el("p", "addr", where));
    if (item.source === "user") body.appendChild(userBadge());
    if (item.types.length) {
      const chips = el("div", "chips");
      for (const t of item.types) chips.appendChild(el("span", "chip static", t.name));
      body.appendChild(chips);
    }
    li.appendChild(body);

    li.addEventListener("mouseenter", () => highlight(item.id, { openPopup: false }));
    function select() {
      highlight(item.id, { openPopup: true, pan: true });
      if (mobileMq.matches && sheetState !== "peek") applySheet("peek");
    }
    li.addEventListener("click", (e) => {
      if (e.target.closest("a")) return;   // перехід за посиланням не перехоплюємо
      select();
    });
    li.addEventListener("keydown", (e) => {
      if (e.target === li && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); select(); }
    });
    return li;
  }

  function buildPopup(item) {
    const box = el("div", "popup");
    const titleEl = el("div", "popup-title", item.name);
    titleEl.title = item.name;
    box.appendChild(titleEl);
    const meta = el("div", "popup-meta");
    meta.appendChild(statusSpan(item.open_status));
    if (hasDistance(item)) meta.append(" · ", el("span", "distance", formatKm(item.distance_km)));
    box.appendChild(meta);
    if (item.source === "user") box.appendChild(userBadge());
    const actions = el("div", "popup-actions");
    const more = el("a", "pbtn primary", "Детальніше");
    more.href = "/service/" + encodeURIComponent(item.id);
    more.id = "popup-more-" + item.id;
    more.addEventListener("click", (e) => interceptOpen(e, item, more));
    const route = el("a", "pbtn", "Маршрут");
    route.href = googleRouteUrl(item.lat, item.lon, state.origin);
    route.target = "_blank";
    route.rel = "noopener noreferrer";
    actions.append(more, route);
    box.appendChild(actions);
    return box;
  }

  /** Підсвічує картку й маркер; за потреби відкриває popup і прокручує список. */
  function highlight(id, { openPopup = true, scrollCard = false, pan = false } = {}) {
    if (activeId !== null && activeId !== id) {
      const prevCard = cardsById.get(activeId);
      const prevBadge = badgesById.get(activeId);
      const prevMarker = markersById.get(activeId);
      if (prevCard) prevCard.classList.remove("active");
      if (prevBadge) prevBadge.classList.remove("active");
      if (prevMarker) prevMarker.setZIndexOffset(0);
    }
    activeId = id;
    const card = cardsById.get(id);
    const marker = markersById.get(id);
    const badge = badgesById.get(id);
    if (card) {
      card.classList.add("active");
      if (scrollCard) card.scrollIntoView({ block: "nearest", behavior: reducedMq.matches ? "auto" : "smooth" });
    }
    if (badge) badge.classList.add("active");
    if (marker) {
      marker.setZIndexOffset(900);
      if (openPopup) marker.openPopup();
      if (pan) map.panTo(marker.getLatLng());
    }
  }


  // ---------- Додавання сервісу (ФВ-27, ФВ-28) ----------
  // Крок 1: режим вибору місця (банер + перетягуваний пін). Крок 2: форма-діалог. Сервер — джерело істини для валідації.
  const addUi = {
    btn: $("add-btn"), menuAdd: $("menu-add"), mapEl: $("map"),
    banner: $("pick-banner"), hint: $("pick-hint"), confirm: $("pick-confirm"), cancel: $("pick-cancel"),
    backdrop: $("add-dialog-backdrop"), dialog: $("add-dialog"), close: $("add-close"), form: $("add-form"),
    error: $("add-error"), typesMain: $("add-types-main"), typesMore: $("add-types-more"), typesMoreWrap: $("add-types-more-wrap"),
    hours: $("add-hours"), hoursHelp: $("add-hours-help"), hoursHelpText: $("add-hours-help-text"), hp: $("add-hp"),
    coords: $("add-coords"), change: $("add-change-place"), submit: $("add-submit"), spinner: $("add-spinner"),
    submitLabel: $("add-submit-label"), cancelForm: $("add-cancel"),
  };
  // Поля форми: ключ збігається з ім'ям поля в API (loc[-1] у помилках 422)
  const ADD_FIELDS = {
    name: { input: () => $("add-name"), err: $("add-name-error") },
    types: { input: () => addUi.form.querySelector('input[name="types"]'), err: $("add-types-error") },
    address: { input: () => $("add-address"), err: $("add-address-error") },
    phone: { input: () => $("add-phone"), err: $("add-phone-error") },
    website: { input: () => $("add-website"), err: $("add-website-error") },
    opening_hours: { input: () => addUi.hours, err: $("add-hours-error") },
  };
  const add = { picking: false, pin: null, trigger: null, coords: null, sending: false };

  function pinIcon() {
    const box = el("div", "add-pin");
    box.id = "add-pin";
    box.appendChild(svgIcon("pin"));
    return L.divIcon({ className: "add-pin-wrap", html: box, iconSize: [36, 36], iconAnchor: [18, 33] });
  }

  function placePin(latlng) {
    if (add.pin) {
      add.pin.setLatLng(latlng);
    } else {
      add.pin = L.marker(latlng, {
        icon: pinIcon(), draggable: true, keyboard: true, zIndexOffset: 2000, title: "Місце нового сервісу",
      }).addTo(map);
    }
    addUi.confirm.disabled = false;
    addUi.hint.textContent = "Помаранчевий пін можна перетягнути, щоб уточнити місце.";
  }

  function removePin() {
    if (add.pin) add.pin.remove();
    add.pin = null;
  }

  function restoreAddFocus() {
    const t = add.trigger && document.contains(add.trigger) && add.trigger.offsetParent !== null ? add.trigger : addUi.btn;
    if (t) t.focus();
  }

  function startAdd(trigger) {
    if (add.picking) return;
    add.trigger = trigger || addUi.btn;
    closeMenu(); closeSuggestions(); closeRadiusMenu(); map.closePopup();
    add.picking = true;
    ui.app.classList.add("picking");
    addUi.mapEl.classList.add("picking");
    addUi.banner.hidden = false;
    addUi.confirm.disabled = !add.pin;
    if (add.pin) {
      map.panTo(add.pin.getLatLng());
    } else if (state.origin) {
      placePin(L.latLng(state.origin.lat, state.origin.lon));
      addUi.hint.textContent = "Пін поставлено в поточній точці пошуку — натисніть «Використати цю точку», перетягніть пін або клацніть на карті.";
    } else {
      addUi.hint.textContent = "Після клацання з'явиться помаранчевий пін, який можна перетягнути.";
    }
    addUi.banner.focus();
  }

  function stopPick() {
    add.picking = false;
    ui.app.classList.remove("picking");
    addUi.mapEl.classList.remove("picking");
    addUi.banner.hidden = true;
  }

  function cancelPick() {
    if (!add.picking) return;
    stopPick();
    removePin();
    restoreAddFocus();
  }

  function confirmPick() {
    if (!add.pin) return;
    const ll = add.pin.getLatLng();
    add.coords = { lat: round6(ll.lat), lon: round6(ll.lng) };
    stopPick();
    openAddForm();
  }

  addUi.btn.addEventListener("click", () => startAdd(addUi.btn));
  addUi.menuAdd.addEventListener("click", () => startAdd(addUi.btn));
  addUi.cancel.addEventListener("click", cancelPick);
  addUi.confirm.addEventListener("click", confirmPick);
  addUi.banner.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancelPick(); } });

  // --- Форма ---
  function typeCheck(code, label, iconName) {
    const wrap = el("label", "chip-check");
    const input = el("input");
    input.type = "checkbox";
    input.name = "types";
    input.value = code;
    const text = el("span");
    if (iconName) text.appendChild(svgIcon(iconName));
    text.append(label);
    wrap.append(input, text);
    return wrap;
  }

  let typesBuilt = false;
  async function buildAddTypes() {
    if (typesBuilt) return;
    if (!state.allTypes.length) {
      try { state.allTypes = await Api.serviceTypes(); } catch (_) { showFormError("Не вдалося завантажити види послуг. Закрийте форму й спробуйте ще раз."); return; }
    }
    const byCode = new Map(state.allTypes.map((t) => [t.code, t]));
    const main = new Set(MAIN_TYPES.map((m) => m.code));
    for (const m of MAIN_TYPES) if (byCode.has(m.code)) addUi.typesMain.appendChild(typeCheck(m.code, m.label, m.icon));
    for (const t of state.allTypes) if (!main.has(t.code)) addUi.typesMore.appendChild(typeCheck(t.code, t.name));
    addUi.typesMoreWrap.hidden = !addUi.typesMore.children.length;
    typesBuilt = true;
  }

  function openAddForm() {
    clearFormErrors();
    addUi.coords.textContent = add.coords.lat.toFixed(5) + ", " + add.coords.lon.toFixed(5);
    addUi.backdrop.hidden = false;
    buildAddTypes();
    $("add-name").focus();
  }

  function hideAddForm() { addUi.backdrop.hidden = true; }

  /** Закриття (×, Esc): чернетка полів лишається, пін прибирається. */
  function closeAddForm() {
    if (addUi.backdrop.hidden || add.sending) return;
    hideAddForm();
    removePin();
    restoreAddFocus();
  }

  function resetAddForm() {
    addUi.form.reset();
    clearFormErrors();
    setHoursHelp(false);
  }

  addUi.close.addEventListener("click", closeAddForm);
  addUi.cancelForm.addEventListener("click", () => { resetAddForm(); closeAddForm(); });
  addUi.change.addEventListener("click", () => {
    if (add.sending) return;
    hideAddForm();
    startAdd(add.trigger);
  });
  addUi.backdrop.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeAddForm(); return; }
    if (e.key !== "Tab") return;   // «пастка» фокуса всередині діалогу (поле-пастка має tabindex=-1 і пропускається)
    const focusable = [...addUi.dialog.querySelectorAll("button, input, summary, a[href]")]
      .filter((n) => !n.disabled && n.tabIndex >= 0 && n.offsetParent !== null);
    if (!focusable.length) return;
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === addUi.dialog)) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });

  function setHoursHelp(open) {
    addUi.hoursHelp.setAttribute("aria-expanded", String(open));
    addUi.hoursHelpText.hidden = !open;
  }
  addUi.hoursHelp.addEventListener("click", () => setHoursHelp(addUi.hoursHelpText.hidden));

  // --- Помилки ---
  function clearFormErrors() {
    addUi.error.hidden = true;
    addUi.error.replaceChildren();
    for (const f of Object.values(ADD_FIELDS)) {
      f.err.hidden = true;
      f.err.textContent = "";
      const input = f.input();
      if (input) input.removeAttribute("aria-invalid");
    }
  }

  function setFieldError(field, text) {
    const f = ADD_FIELDS[field];
    f.err.textContent = text;
    f.err.hidden = false;
    const input = f.input();
    if (input) input.setAttribute("aria-invalid", "true");
  }

  function showFormError(text, link) {
    addUi.error.replaceChildren(el("span", "", text));
    if (link) {
      const a = el("a", "", link.text);
      a.href = link.href;
      addUi.error.appendChild(a);
    }
    addUi.error.hidden = false;
    addUi.error.scrollIntoView({ block: "nearest" });
  }

  function focusFirstError(fields) {
    const order = Object.keys(ADD_FIELDS).filter((k) => fields.includes(k));
    const input = order.length ? ADD_FIELDS[order[0]].input() : null;
    if (input) input.focus();
  }

  function selectedTypeCodes() {
    return [...addUi.form.querySelectorAll('input[name="types"]:checked')].map((i) => i.value);
  }

  /** Клієнтська перевірка, що дзеркалить сервер (name ≥ 2, ≥ 1 вид, сайт — http(s)://). */
  function validateAddForm() {
    const errs = {};
    const name = $("add-name").value.trim();
    if (name.length < 2) errs.name = "Вкажіть назву — щонайменше 2 символи.";
    else if (name.length > 100) errs.name = "Назва не може бути довшою за 100 символів.";
    if (selectedTypeCodes().length === 0) errs.types = "Оберіть щонайменше один вид послуг.";
    if ($("add-address").value.trim().length > 150) errs.address = "Адреса не може бути довшою за 150 символів.";
    const site = $("add-website").value.trim();
    if (site && !/^https?:\/\/\S+$/i.test(site)) errs.website = "Адреса сайту має починатися з http:// або https://";
    else if (site.length > 200) errs.website = "Адреса сайту не може бути довшою за 200 символів.";
    if (addUi.hours.value.trim().length > 120) errs.opening_hours = "Графік не може бути довшим за 120 символів.";
    return errs;
  }

  function serverMessage(msg) {
    const text = String(msg || "").replace(/^Value error,\s*/i, "");
    return /[А-Яа-яІіЇїЄєҐґ]/.test(text) ? text : "Некоректне значення.";
  }

  function setSending(on) {
    add.sending = on;
    addUi.submit.disabled = on;
    addUi.submit.setAttribute("aria-busy", String(on));
    addUi.spinner.hidden = !on;
    addUi.submitLabel.textContent = on ? "Зберігаємо…" : "Додати сервіс";
  }

  function handleAddError(res) {
    const detail = res.data ? res.data.detail : null;
    if (res.status === 409) {
      const id = res.data && res.data.existing_id;
      showFormError(typeof detail === "string" ? detail : "Такий сервіс уже є поруч",
        id ? { href: "/service/" + encodeURIComponent(id), text: "Відкрити наявний сервіс" } : null);
    } else if (res.status === 422 && Array.isArray(detail)) {
      const bad = [], general = [];
      for (const item of detail) {
        const key = Array.isArray(item.loc) ? String(item.loc[item.loc.length - 1]) : "";
        if (ADD_FIELDS[key]) { setFieldError(key, serverMessage(item.msg)); bad.push(key); } else general.push(serverMessage(item.msg));
      }
      if (general.length) showFormError(general.join(" "));
      focusFirstError(bad);
    } else if (res.status === 422) {
      showFormError(typeof detail === "string" ? detail : "Дані не пройшли перевірку.");
    } else if (res.status === 429) {
      const secs = parseInt(res.retryAfter, 10);
      const wait = Number.isFinite(secs) && secs > 0 ? " Спробуйте приблизно через " + Math.max(1, Math.ceil(secs / 60)) + " хв." : "";
      const base = typeof detail === "string" ? detail : "Забагато нових сервісів. Спробуйте пізніше.";
      showFormError((/[.!…]$/.test(base) || !wait ? base : base + ".") + wait);
    } else {
      showFormError(typeof detail === "string" ? detail : "Не вдалося додати сервіс (помилка " + res.status + "). Спробуйте ще раз.");
    }
  }

  addUi.form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (add.sending) return;
    clearFormErrors();
    const errs = validateAddForm();
    const bad = Object.keys(errs);
    if (bad.length) {
      for (const k of bad) setFieldError(k, errs[k]);
      focusFirstError(bad);
      return;
    }
    const payload = {
      name: $("add-name").value.trim(), types: selectedTypeCodes(),
      lat: add.coords.lat, lon: add.coords.lon, hp: addUi.hp.value,
    };
    for (const [key, value] of [["address", $("add-address").value], ["phone", $("add-phone").value],
      ["website", $("add-website").value], ["opening_hours", addUi.hours.value]]) {
      if (value.trim()) payload[key] = value.trim();
    }
    setSending(true);
    let res;
    try {
      res = await Api.addService(payload);
    } catch (_) {
      setSending(false);
      showFormError("Не вдалося з'єднатися із сервером. Перевірте з'єднання та спробуйте ще раз.");
      return;
    }
    setSending(false);
    if (res.ok) onAdded(); else handleAddError(res);
  });

  // --- Успіх (ФВ-27, v1.12): сервіс на модерації й нікому не видимий, тому його не шукаємо і не показуємо на карті ---
  const MODERATION_TOAST = "Дякуємо! Сервіс з'явиться на карті після перевірки.";
  function onAdded() {
    hideAddForm();
    removePin();
    resetAddForm();
    showGeoMessage(MODERATION_TOAST, 6000);
    restoreAddFocus();
  }

  // ---------- Панель опису сервісу (ФВ-22, v1.9) ----------
  // Замість переходу на /service/{id}: у бічній панелі (на телефоні — у нижній шторці) висувається опис; адреса — ?service=ID.
  const details = {
    open: false, id: null, data: null, trigger: null, controller: null,
    pushed: false,        // чи додано запис в історію (тоді «закрити» = history.back())
    listScroll: 0, sheetBefore: "peek", prevActive: null, revealed: false, initial: false,
  };

  function serviceParam() {
    const v = new URLSearchParams(window.location.search).get("service");
    return v && /^\d+$/.test(v) ? Number(v) : null;
  }

  /** Лише звичайний лівий клік перехоплюється; середня кнопка, Ctrl/Cmd/Shift/Alt — стандартна навігація (нова вкладка). */
  function interceptOpen(e, item, trigger) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    openDetails(item.id, { trigger, name: item.name });
  }

  function telHref(phone) {
    if (!phone) return null;
    const first = String(phone).split(";")[0].split(",")[0];
    const cleaned = first.replace(/[^0-9+]/g, "");
    return cleaned || null;
  }
  function safeHttpUrl(url) {
    if (!url) return null;
    try {
      const u = new URL(String(url).trim());
      return u.protocol === "http:" || u.protocol === "https:" ? u.href : null;
    } catch (_) { return null; }
  }
  function formatDate(iso) {
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? "—" : d.toLocaleDateString("uk-UA", { day: "2-digit", month: "2-digit", year: "numeric" });
  }

  /** Стан вмісту: "loading" | "error" | "ready". */
  function setDetailsView(kind) {
    dv.skeleton.hidden = kind !== "loading";
    dv.error.hidden = kind !== "error";
    dv.content.hidden = kind !== "ready";
    dv.root.setAttribute("aria-busy", String(kind === "loading"));
    if (kind !== "ready") {
      dv.whereLine.hidden = true;
      dv.badge.replaceChildren(el("span", "sk sk-circle big"));
    }
  }

  function setDd(node, ...children) { node.replaceChildren(...children); }

  function renderDetails(d) {
    dv.title.textContent = d.name;
    dv.badge.replaceChildren(badgeElement(d.open_status, primaryIcon(d.types), "big"));
    const where = [d.settlement, d.address].filter(Boolean).join(", ");
    dv.where.textContent = where || "Адресу не вказано";
    dv.whereLine.hidden = false;

    const known = STATUS_TEXT[d.open_status] ? d.open_status : "unknown";
    dv.status.className = "status-pill st-" + known;
    dv.status.textContent = STATUS_TEXT[known];
    if (state.origin && Number.isFinite(d.lat) && Number.isFinite(d.lon)) {
      dv.distance.textContent = formatKm(haversineKm(state.origin.lat, state.origin.lon, d.lat, d.lon));
      dv.distance.hidden = false;
    } else {
      dv.distance.hidden = true;
    }
    const isUser = d.source === "user";
    dv.userLine.hidden = !isUser;
    dv.added.textContent = isUser && d.created_at ? "Додано: " + formatDate(d.created_at) : "";

    dv.route.href = googleRouteUrl(d.lat, d.lon, state.origin);
    dv.routeOsm.href = osmRouteUrl(d.lat, d.lon, state.origin);
    const tel = telHref(d.phone);
    dv.call.hidden = !tel;
    if (tel) dv.call.href = "tel:" + tel;
    const site = safeHttpUrl(d.website);
    dv.site.hidden = !site;
    if (site) dv.site.href = site;
    dv.openPage.href = "/service/" + encodeURIComponent(d.id);

    // Графік роботи: сирий рядок + пояснення, якщо статус невідомий
    if (d.opening_hours) {
      const parts = [el("code", "", d.opening_hours)];
      if (d.open_status === "unknown") parts.push(el("br"), el("small", "", "Не вдалося розпізнати графік — перевірте за телефоном."));
      setDd(dv.hours, ...parts);
    } else {
      setDd(dv.hours, "Графік не вказано" + (isUser ? "" : " в OpenStreetMap"));
    }
    dv.types.replaceChildren(...(d.types.length ? d.types.map((t) => el("span", "chip static", t.name)) : ["—"]));
    if (tel) {
      const a = el("a", "", d.phone);
      a.href = "tel:" + tel;
      setDd(dv.phone, a);
    } else {
      setDd(dv.phone, "—");
    }
    if (site) {
      const a = el("a", "", d.website);
      a.href = site; a.target = "_blank"; a.rel = "noopener noreferrer";
      setDd(dv.website, a);
    } else {
      setDd(dv.website, d.website ? String(d.website) : "—");
    }
    setDd(dv.updated, d.updated_at ? formatDate(d.updated_at) : "—");
    setDetailsView("ready");
  }

  /** Відступи вільної від панелі частини карти (для panBy / flyTo). */
  function viewPadding() {
    if (mobileMq.matches) {
      return { left: 24, right: 24, top: 90, bottom: sheetHeights()[sheetState] + 24 };
    }
    return { left: 440, right: 72, top: 40, bottom: 40 };
  }

  /** Мінімальне зсування карти, щоб маркер не ховався за панеллю чи шторкою. */
  function revealLatLng(ll) {
    const pad = viewPadding(), size = map.getSize(), m = 40;
    const pt = map.latLngToContainerPoint(ll);
    const minX = pad.left + m, maxX = size.x - pad.right - m, minY = pad.top + m, maxY = size.y - pad.bottom - m;
    const dx = pt.x < minX ? pt.x - minX : (pt.x > maxX ? pt.x - maxX : 0);
    const dy = pt.y < minY ? pt.y - minY : (pt.y > maxY ? pt.y - maxY : 0);
    if (dx || dy) map.panBy([dx, dy], { animate: !reducedMq.matches });
  }

  /** Переліт до сервісу так, щоб він опинився по центру вільної частини карти. */
  function flyToLatLng(ll) {
    const z = Math.max(map.getZoom(), 15), pad = viewPadding();
    const shift = L.point((pad.left - pad.right) / 2, (pad.top - pad.bottom) / 2);
    const center = map.unproject(map.project(ll, z).subtract(shift), z);
    if (reducedMq.matches) map.setView(center, z, { animate: false }); else map.flyTo(center, z);
  }

  function revealDetails(ll) {
    details.revealed = true;
    if (details.initial || !map.getBounds().contains(ll)) { details.initial = false; flyToLatLng(ll); } else revealLatLng(ll);
  }

  function clearHighlight() {
    if (activeId === null) return;
    const c = cardsById.get(activeId), b = badgesById.get(activeId), m = markersById.get(activeId);
    if (c) c.classList.remove("active");
    if (b) b.classList.remove("active");
    if (m) m.setZIndexOffset(0);
    activeId = null;
  }

  /** Виділяє маркер сервісу з відкритою панеллю (помаранчеве кільце); якщо його немає у видачі — тимчасовий маркер. */
  function syncDetailsMarker() {
    detailsLayer.clearLayers();
    if (!details.open) return;
    if (markersById.has(details.id)) { highlight(details.id, { openPopup: false }); return; }
    clearHighlight();
    const d = details.data;
    if (!d) return;
    const icon = L.divIcon({
      className: "svc-marker", html: badgeElement(d.open_status, primaryIcon(d.types), "marker active"),
      iconSize: [32, 32], iconAnchor: [16, 16],
    });
    L.marker([d.lat, d.lon], { icon, keyboard: false, zIndexOffset: 900 }).addTo(detailsLayer)
      .bindTooltip(el("span", "", d.name), { direction: "top", offset: [0, -18], className: "svc-tip" });
  }

  async function loadDetails() {
    if (details.controller) details.controller.abort();
    const ctl = new AbortController();
    details.controller = ctl;
    const id = details.id;
    setDetailsView("loading");
    try {
      const data = await Api.service(id, ctl.signal);
      if (!details.open || details.id !== id) return;
      details.data = data;
      renderDetails(data);
      syncDetailsMarker();
      if (!details.revealed) revealDetails(L.latLng(data.lat, data.lon));
    } catch (err) {
      if (err.name === "AbortError") return;
      if (!details.open || details.id !== id) return;
      dv.errorText.textContent = "Не вдалося завантажити опис сервісу: " + err.message + ".";
      setDetailsView("error");
      if (dv.title.textContent === "Завантаження…") dv.title.textContent = "Опис недоступний";
    }
  }

  function openDetails(rawId, { trigger = null, name = "", fromHistory = false, initial = false } = {}) {
    const id = Number(rawId);
    const wasOpen = details.open;
    if (!wasOpen) {
      details.listScroll = ui.body.scrollTop;
      details.sheetBefore = sheetState;
      details.prevActive = activeId;
      details.trigger = trigger || (document.activeElement && document.activeElement !== document.body ? document.activeElement : null);
      details.pushed = !initial;
    }
    details.open = true;
    details.id = id;
    details.data = null;
    details.initial = initial;
    details.revealed = false;
    map.closePopup(); closeSuggestions(); closeRadiusMenu(); closeMenu();

    if (!fromHistory) {
      const url = "?service=" + id;
      if (wasOpen || initial) history.replaceState({ service: id }, "", url);
      else history.pushState({ service: id }, "", url);
    } else if (!wasOpen) {
      details.pushed = true;
    }

    dv.title.textContent = name || "Завантаження…";
    dv.openPage.href = "/service/" + id;
    ui.sheet.classList.add("show-details");
    dv.root.inert = false;
    ui.listView.inert = true;
    dv.scroll.scrollTop = 0;
    if (mobileMq.matches) applySheet("half");
    setDetailsView("loading");
    dv.title.focus({ preventScroll: true });

    const m = markersById.get(id);
    if (m) { syncDetailsMarker(); revealDetails(m.getLatLng()); }
    loadDetails();
  }

  function hideDetails() {
    if (!details.open) return;
    if (details.controller) details.controller.abort();
    details.controller = null;
    const id = details.id;
    details.open = false;
    details.id = null;
    details.data = null;
    ui.sheet.classList.remove("show-details");
    dv.root.inert = true;
    ui.listView.inert = false;
    detailsLayer.clearLayers();
    if (mobileMq.matches) applySheet(details.sheetBefore);
    ui.body.scrollTop = details.listScroll;
    // Виділення: сервіс, що переглядався, лишається вибраним у списку; інакше — те, що було до відкриття
    if (markersById.has(id)) highlight(id, { openPopup: false });
    else if (details.prevActive !== null && markersById.has(details.prevActive)) highlight(details.prevActive, { openPopup: false });
    else clearHighlight();
    // Фокус — на елемент, що відкрив панель (або на маркер / ручку, якщо його вже немає)
    const t = details.trigger;
    details.trigger = null;
    const mk = markersById.get(id);
    const fallback = (mk && mk.getElement()) || (mobileMq.matches ? ui.handle : ui.omni);
    const target = t && document.contains(t) && t.offsetParent !== null ? t : fallback;
    if (target) target.focus({ preventScroll: true });
  }

  /** Закриття користувачем (Назад до списку, ×, Esc): повернення в історії або заміна адреси на базову. */
  function requestCloseDetails() {
    if (!details.open) return;
    if (details.pushed && history.state && history.state.service) {
      history.back();   // popstate закриє панель
    } else {
      history.replaceState(null, "", window.location.pathname);
      hideDetails();
    }
  }

  window.addEventListener("popstate", () => {
    const id = serviceParam();
    if (id !== null) {
      if (!details.open || details.id !== id) openDetails(id, { fromHistory: true });
    } else if (details.open) {
      hideDetails();
    }
  });

  dv.back.addEventListener("click", requestCloseDetails);
  dv.close.addEventListener("click", requestCloseDetails);
  dv.retry.addEventListener("click", loadDetails);

  // «Поділитися»: на телефоні — системне меню (якщо є), інакше копіювання абсолютного посилання
  async function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      try { await navigator.clipboard.writeText(text); return true; } catch (_) { /* пробуємо запасний спосіб */ }
    }
    const ta = el("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (_) { ok = false; }
    ta.remove();
    return ok;
  }

  dv.share.addEventListener("click", async () => {
    if (!details.id) return;
    const url = window.location.origin + "/service/" + encodeURIComponent(details.id);
    const title = details.data ? details.data.name : "Автосервіс";
    if (mobileMq.matches && typeof navigator.share === "function") {
      try { await navigator.share({ title, url }); return; } catch (err) { if (err && err.name === "AbortError") return; }
    }
    const ok = await copyText(url);
    showGeoMessage(ok ? "Посилання скопійовано" : "Не вдалося скопіювати. Посилання: " + url, ok ? 3000 : 8000);
  });

  // ---------- Загальні клавіші ----------
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeRadiusMenu(); closeMenu();
      if (add.picking) { cancelPick(); return; }
      const overlay = !ui.help.hidden || !addUi.backdrop.hidden;
      if (details.open && !overlay && !e.defaultPrevented) { e.preventDefault(); requestCloseDetails(); }
    }
  });

  // ---------- Ініціалізація (ФВ-24: відновлення стану) ----------
  async function init() {
    restoreFilters();
    applyMode();
    renderOriginLine();
    setStatus("Оберіть точку пошуку, щоб побачити найближчі автосервіси.", "idle");
    const saved = Store.read(ORIGIN_KEY);
    await Promise.all([loadTypes(), loadSettlements()]);
    if (saved && Number.isFinite(saved.lat) && Number.isFinite(saved.lon)) {
      setOrigin({
        lat: saved.lat, lon: saved.lon,
        label: typeof saved.label === "string" ? saved.label : "Збережена точка",
        source: typeof saved.source === "string" ? saved.source : "map",
      }, { restoring: true, noPan: true });
    }
    const sid = serviceParam();   // пряме посилання /?service=ID — відкрити панель опису
    if (sid !== null) openDetails(sid, { initial: true });
  }
  init();
})();
