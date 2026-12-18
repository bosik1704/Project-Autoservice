/* Сторінка сервісу: карта з маркером-бейджем та посилання на маршрут від збереженої точки. */
"use strict";

(function () {
  const root = document.getElementById("service");
  if (!root) return;
  const lat = parseFloat(root.dataset.lat);
  const lon = parseFloat(root.dataset.lon);

  const map = L.map("service-map", { zoomControl: false }).setView([lat, lon], 15);
  const baseMap = createBaseMap(map);
  map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener noreferrer">Leaflet</a>');
  L.control.zoom({ position: "bottomright", zoomInTitle: "Збільшити", zoomOutTitle: "Зменшити" }).addTo(map);
  addMapTypeControl(map, baseMap);

  const icon = L.divIcon({
    className: "svc-marker",
    html: badgeElement(root.dataset.status, root.dataset.icon || "wrench", "marker active"),
    iconSize: [32, 32], iconAnchor: [16, 16], popupAnchor: [0, -18],
  });
  L.marker([lat, lon], { icon, keyboard: false }).addTo(map)
    .bindTooltip(el("span", "", root.dataset.name || ""), { direction: "top", offset: [0, -18], className: "svc-tip" });

  // Маршрут: якщо в localStorage є точка пошуку — додаємо її як початок
  const origin = Store.read(ORIGIN_KEY);
  if (origin && Number.isFinite(origin.lat) && Number.isFinite(origin.lon)) {
    document.getElementById("route-google").href = googleRouteUrl(lat, lon, origin);
    document.getElementById("route-osm").href =
      "https://www.openstreetmap.org/directions?engine=fossgis_osrm_car&route=" +
      encodeURIComponent(origin.lat + "," + origin.lon + ";" + lat + "," + lon);
  }
})();
