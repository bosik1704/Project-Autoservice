/* Допоміжні функції: API (fetch JSON), localStorage, тема (світла/темна), карта (Stadia Maps / Esri), іконки. */
"use strict";

/** Приватність (НФВ-10): координати користувача округлюються до 3 знаків (≈100 м) до будь-якого звернення до сервера. */
function roundCoord(x) {
  return Math.round(Number(x) * 1000) / 1000;
}

/** Копія параметрів запиту, де lat/lon округлено (єдине місце, через яке координати потрапляють в URL). */
function privateParams(params) {
  const out = Object.assign({}, params);
  for (const key of ["lat", "lon"]) {
    if (out[key] !== undefined && out[key] !== null && out[key] !== "") out[key] = roundCoord(out[key]);
  }
  return out;
}

const Api = {
  /** GET-запит до API; повертає розпарсений JSON або кидає Error із повідомленням. */
  async get(path, params = {}, signal) {
    const url = new URL(path, window.location.origin);
    for (const [key, value] of Object.entries(privateParams(params))) {
      if (value !== undefined && value !== null && value !== "") {
        url.searchParams.set(key, String(value));
      }
    }
    const response = await fetch(url, { headers: { Accept: "application/json" }, signal });
    if (!response.ok) {
      let detail = "Помилка сервера (" + response.status + ")";
      try {
        const body = await response.json();
        if (typeof body.detail === "string") detail = body.detail;
      } catch (_) { /* тіло не JSON — лишаємо типове повідомлення */ }
      throw new Error(detail);
    }
    return response.json();
  },

  /** POST JSON; не кидає помилку на 4xx/5xx — повертає { ok, status, data, retryAfter } (мережева помилка — виняток fetch). */
  async postJson(path, body, signal) {
    const response = await fetch(new URL(path, window.location.origin), {
      method: "POST",
      headers: { Accept: "application/json", "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
    let data = null;
    try { data = await response.json(); } catch (_) { /* тіло не JSON */ }
    return { ok: response.ok, status: response.status, data, retryAfter: response.headers.get("Retry-After") };
  },

  nearest(params, signal) { return Api.get("/api/services/nearest", params, signal); },
  searchText(params, signal) { return Api.get("/api/services?" + new URLSearchParams(privateParams(params)).toString(), {}, signal); },
  service(id, signal) { return Api.get("/api/services/" + encodeURIComponent(id), {}, signal); },
  serviceTypes() { return Api.get("/api/service-types"); },
  settlements() { return Api.get("/api/settlements"); },
  addService(payload) { return Api.postJson("/api/services", payload); },
};

/** Відстань у форматі «2,9 км» (десяткова кома). */
function formatKm(value) {
  return value.toLocaleString("uk-UA", { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + " км";
}

/** Безпечне читання/запис localStorage (може бути недоступний). */
const Store = {
  read(key) {
    try { return JSON.parse(localStorage.getItem(key)); } catch (_) { return null; }
  },
  write(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (_) { /* ігноруємо */ }
  },
  remove(key) {
    try { localStorage.removeItem(key); } catch (_) { /* ігноруємо */ }
  },
};

const ORIGIN_KEY = "autoservice.origin";
const FILTERS_KEY = "autoservice.filters";
const STATUS_TEXT = { open: "Відчинено", closed: "Зачинено", unknown: "Графік невідомий" };

/** Тема інтерфейсу (ФВ-25): «light» | «dark». Початкове значення виставляє inline-скрипт у <head> (до першого малювання). */
const THEME_KEY = "autoservice.theme";
const Theme = (function () {
  const mq = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  const listeners = [];

  function stored() {
    try {
      const v = localStorage.getItem(THEME_KEY);
      return v === "light" || v === "dark" ? v : null;
    } catch (_) { return null; }
  }
  function system() { return mq && mq.matches ? "dark" : "light"; }
  function current() { return document.documentElement.dataset.theme === "dark" ? "dark" : "light"; }

  function syncButton() {
    const btn = document.getElementById("theme-toggle");
    if (btn) btn.setAttribute("aria-pressed", String(current() === "dark"));
  }
  function apply(theme) {
    document.documentElement.dataset.theme = theme;
    syncButton();
    for (const fn of listeners) fn(theme);
  }
  function set(theme) {
    try { localStorage.setItem(THEME_KEY, theme); } catch (_) { /* ігноруємо */ }
    apply(theme);
  }

  // Системна схема змінилась, а явного вибору немає — слідуємо за системою
  if (mq) {
    const onSystem = () => { if (!stored() && system() !== current()) apply(system()); };
    if (mq.addEventListener) mq.addEventListener("change", onSystem); else if (mq.addListener) mq.addListener(onSystem);
  }

  const btn = document.getElementById("theme-toggle");
  if (btn) btn.addEventListener("click", () => set(current() === "dark" ? "light" : "dark"));
  if (!document.documentElement.dataset.theme) document.documentElement.dataset.theme = stored() || system();
  syncButton();

  return { current, set, onChange(fn) { listeners.push(fn); } };
})();

/** Підкладки карти: Stadia «Alidade Smooth» (світла тема), Stadia «Alidade Smooth Dark» (темна, без CSS-фільтра) і супутник Esri
 *  World Imagery з накладеним шаром підписів (ФВ-29). На localhost Stadia працює без ключа. */
const STADIA_ATTRIBUTION =
  '&copy; <a href="https://stadiamaps.com/" target="_blank" rel="noopener noreferrer">Stadia Maps</a> ' +
  '&copy; <a href="https://openmaptiles.org/" target="_blank" rel="noopener noreferrer">OpenMapTiles</a> ' +
  '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">OpenStreetMap</a> contributors';
const ESRI_ATTRIBUTION =
  'Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community';
const TILE_URL_LIGHT = "https://tiles.stadiamaps.com/tiles/alidade_smooth/{z}/{x}/{y}{r}.png";
const TILE_URL_DARK = "https://tiles.stadiamaps.com/tiles/alidade_smooth_dark/{z}/{x}/{y}{r}.png";
const ESRI_BASE = "https://server.arcgisonline.com/ArcGIS/rest/services/";
const TILE_URL_SATELLITE = ESRI_BASE + "World_Imagery/MapServer/tile/{z}/{y}/{x}";
const TILE_URL_PLACES = ESRI_BASE + "Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}";
const MAPTYPE_KEY = "autoservice.maptype";

/** Вид карти «scheme» | «satellite» (збережений у localStorage). */
function readMapType() {
  try {
    const v = localStorage.getItem(MAPTYPE_KEY);
    return v === "satellite" ? "satellite" : "scheme";
  } catch (_) { return "scheme"; }
}

/** Створює підкладки й перемикає їх без зміни центру/масштабу. Повертає { getType, setType, toggle }.
 *  Схема залежить від теми (світла/темна); у супутниковому режимі зміна теми підкладку не чіпає. */
function createBaseMap(map) {
  const light = L.tileLayer(TILE_URL_LIGHT, { maxZoom: 20, attribution: STADIA_ATTRIBUTION });
  const dark = L.tileLayer(TILE_URL_DARK, { maxZoom: 20, attribution: STADIA_ATTRIBUTION });
  const zoomOpts = { maxNativeZoom: 19, maxZoom: 20 };
  const imagery = L.tileLayer(TILE_URL_SATELLITE, Object.assign({ attribution: ESRI_ATTRIBUTION }, zoomOpts));
  const places = L.tileLayer(TILE_URL_PLACES, zoomOpts);
  const all = [light, dark, imagery, places];
  let type = readMapType();
  const listeners = [];

  function refresh() {
    const wanted = type === "satellite"
      ? [imagery, places]
      : [Theme.current() === "dark" ? dark : light];
    for (const layer of all) if (!wanted.includes(layer) && map.hasLayer(layer)) map.removeLayer(layer);
    wanted.forEach((layer, i) => {
      if (!map.hasLayer(layer)) layer.addTo(map);
      if (layer.setZIndex) layer.setZIndex(i + 1);
    });
  }
  function setType(next, persist = true) {
    type = next === "satellite" ? "satellite" : "scheme";
    if (persist) { try { localStorage.setItem(MAPTYPE_KEY, type); } catch (_) { /* ігноруємо */ } }
    refresh();
    for (const fn of listeners) fn(type);
  }
  Theme.onChange(() => { if (type === "scheme") refresh(); });
  refresh();
  return {
    getType: () => type,
    setType,
    toggle() { setType(type === "satellite" ? "scheme" : "satellite"); },
    onChange(fn) { listeners.push(fn); fn(type); },
  };
}

/** Кругла кнопка #maptype-btn (розмітка в шаблоні): переноситься в кут карти над кнопками масштабу; клік перемикає вид. */
function addMapTypeControl(map, base) {
  const btn = document.getElementById("maptype-btn");
  if (!btn) return;
  const Ctl = L.Control.extend({
    options: { position: "bottomright" },
    onAdd() { L.DomEvent.disableClickPropagation(btn); return btn; },
  });
  new Ctl().addTo(map);
  btn.addEventListener("click", () => base.toggle());
  base.onChange((type) => {
    const sat = type === "satellite";
    btn.setAttribute("aria-pressed", String(sat));
    btn.dataset.maptype = type;
    btn.title = sat ? "Схема" : "Супутник";
    const label = btn.querySelector(".maptype-label");
    if (label) label.textContent = sat ? "Схема" : "Супутник";
  });
}

/** Створює DOM-елемент із класом і текстом (без розмітки з даних). */
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

const SVG_NS = "http://www.w3.org/2000/svg";

/** Іконка зі спрайта в base.html (<symbol id="i-name">), побудована через createElementNS. */
function svgIcon(name, className) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("class", "ico" + (className ? " " + className : ""));
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", "#i-" + name);
  svg.appendChild(use);
  return svg;
}

/** Основна іконка за видами: лише автомийка → drop; шиномонтаж без ремонту → tyre; інакше wrench. */
function primaryIcon(types) {
  const codes = new Set((types || []).map((t) => t.code));
  if (codes.size > 0 && [...codes].every((c) => c === "car_wash")) return "drop";
  if (codes.has("tyres") && !codes.has("repair")) return "tyre";
  return "wrench";
}

/** Круглий «бейдж»: колір — за статусом, іконка — за видом закладу. */
function badgeElement(status, icon, className) {
  const known = STATUS_TEXT[status] ? status : "unknown";
  const node = el("div", "badge-pin st-" + known + (className ? " " + className : ""));
  node.appendChild(svgIcon(icon));
  return node;
}

/** Посилання на маршрут у Google Maps (початок додається, якщо точка пошуку відома). */
function googleRouteUrl(lat, lon, origin) {
  let url = "https://www.google.com/maps/dir/?api=1&destination=" + lat + "," + lon;
  if (origin && Number.isFinite(origin.lat) && Number.isFinite(origin.lon)) {
    url += "&origin=" + origin.lat + "," + origin.lon;
  }
  return url;
}

/** Маршрут в OpenStreetMap: від точки пошуку (якщо відома) або просто мітка на карті. */
function osmRouteUrl(lat, lon, origin) {
  if (origin && Number.isFinite(origin.lat) && Number.isFinite(origin.lon)) {
    return "https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route=" +
      encodeURIComponent(origin.lat + "," + origin.lon + ";" + lat + "," + lon);
  }
  return "https://www.openstreetmap.org/?mlat=" + lat + "&mlon=" + lon + "#map=17/" + lat + "/" + lon;
}
