import type { Map as LibreMap } from "maplibre-gl";
import { useEffect, useRef } from "react";
import { mapStyleFromEnv } from "../mapStyle";
import { PATNA_BOUNDS, PATNA_CENTER, clampToPatna } from "../patna";
import { starfieldBackground } from "./starfield";

// The ONLY file that touches MapLibre. Swap this for Amazon Location later.
// Base style: VITE_MAP_STYLE_URL (Amazon Location) when set, otherwise a plain dark background.

export interface MapPin {
  id: string;
  lat: number;
  lng: number;
  color: string;
  /** "case" renders a teardrop-ish pin, "volunteer" a small dot, "shelter" a square. */
  kind: "case" | "volunteer" | "shelter";
  /** Accessible name, also the hover card's title when `title` is not set. */
  label: string;
  /** Hover card: a short title and a few detail lines (plain text). */
  title?: string;
  details?: string[];
  /** Status dot colour shown before the first detail line (e.g. green = beds free). */
  dot?: string;
  selected?: boolean;
  /** Fades the pin (e.g. a volunteer who was not notified for the selected case). */
  dim?: boolean;
  /** Draws a coloured ring around the pin (e.g. a volunteer who got an offer). */
  ring?: string;
  onSelect?: (id: string) => void;
}

/** A straight line between two points, drawn under the pins (e.g. case → offered volunteer). */
export interface MapLine {
  id: string;
  from: { lat: number; lng: number };
  to: { lat: number; lng: number };
  color: string;
  dashed?: boolean;
}

const LINES = "gm-lines";
function lineData(lines: MapLine[]) {
  return {
    type: "FeatureCollection" as const,
    features: lines.map((l) => ({
      type: "Feature" as const,
      properties: { color: l.color, dashed: l.dashed ? 1 : 0 },
      geometry: { type: "LineString" as const, coordinates: [[l.from.lng, l.from.lat], [l.to.lng, l.to.lat]] },
    })),
  };
}

export interface MapViewProps {
  /** Many-pin mode used by the dashboard (cases, volunteers, shelters). */
  pins?: MapPin[];
  lines?: MapLine[];
  marker?: { lat: number; lng: number };
  /** When set, the map is interactive: clicking picks a point (clamped to Patna). */
  onPick?: (p: { lat: number; lng: number }) => void;
  height?: number | string;
  label?: string;
  /** Keyboard camera shortcuts for the demo: G flies out to the globe, P flies back to Patna. */
  shortcuts?: boolean;
}

/** The globe view over India and the city view, used by the camera shortcuts. */
export const GLOBE_VIEW = { center: [80, 22] as [number, number], zoom: 1.9 };

/** Which camera shortcut a key press means, or null. Ignores typing in fields and modified keys. */
export function cameraShortcut(e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "target">): "globe" | "city" | null {
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  const t = e.target as HTMLElement | null;
  if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName ?? ""))) return null;
  const k = e.key.toLowerCase();
  return k === "g" ? "globe" : k === "p" ? "city" : null;
}

function addNightGlobe(map: LibreMap) {
  const lights = "gm-black-marble";
  map.setProjection({ type: "globe" });
  map.setSky({
    "sky-color": "transparent",
    "horizon-color": "transparent",
    "fog-ground-blend": 1,
    "atmosphere-blend": ["interpolate", ["linear"], ["zoom"], 3, 1, 6, 0],
  });

  // Optional imagery can be unavailable. Preserve MapLibre's default
  // reporting for errors from the base map and other sources.
  map.on("error", (event) => {
    if (!("sourceId" in event && event.sourceId === lights)) console.error(event.error);
  });
  map.addSource(lights, {
    type: "raster",
    tiles: [
      "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/VIIRS_Black_Marble/default/2016-01-01/GoogleMapsCompatible_Level8/{z}/{y}/{x}.png",
    ],
    tileSize: 256,
    maxzoom: 8,
    attribution: "Imagery: NASA GIBS / Black Marble",
  });
  const firstLabel = map.getStyle().layers.find((layer) => layer.type === "symbol");
  map.addLayer({
    id: lights,
    type: "raster",
    source: lights,
    maxzoom: 6,
    paint: {
      "raster-opacity": ["interpolate", ["linear"], ["zoom"], 3, 1, 6, 0],
    },
  }, firstLabel?.id);
  const container = map.getContainer();
  container.style.background = starfieldBackground();
  map.once("remove", () => container.style.removeProperty("background"));
}

/** Below this zoom the dashboard map counts as "far" (globe view). */
export const FAR_ZOOM = 6;

type MarkerLike = { remove: () => unknown };

export function MapView({ marker, pins, lines, onPick, height = 120, label = "Map", shortcuts = false }: MapViewProps) {
  const el = useRef<HTMLDivElement>(null);
  const pickRef = useRef(onPick);
  useEffect(() => { pickRef.current = onPick; });
  const interactive = onPick !== undefined;
  const manyPins = pins !== undefined;
  const markerRef = useRef<{ setLngLat: (l: [number, number]) => unknown } | null>(null);
  const initial = useRef(marker);
  const pinsRef = useRef(pins);
  const syncRef = useRef<() => void>(() => {});
  const linesRef = useRef(lines);
  const syncLinesRef = useRef<() => void>(() => {});

  useEffect(() => {
    let cancelled = false;
    let cleanup = () => {};
    void (async () => {
      try {
        const [maplibregl, worker] = await Promise.all([
          import("maplibre-gl"),
          // MapLibre 6 loads a separate worker module next to its bundle; Vite only emits it when asked for its URL.
          import("maplibre-gl/dist/maplibre-gl-worker.mjs?url"),
          import("maplibre-gl/dist/maplibre-gl.css"),
        ]);
        if (cancelled || !el.current) return;
        maplibregl.setWorkerUrl(new URL(worker.default, window.location.href).href);
        const start = initial.current ?? PATNA_CENTER;
        // The many-pin dashboard map pans and zooms (but picks nothing); single-marker previews stay static.
        const pannable = interactive || manyPins;
        const map = new maplibregl.Map({
          container: el.current,
          style: mapStyleFromEnv(),
          center: [start.lng, start.lat],
          zoom: pannable ? 11 : 13,
          maxBounds: interactive && !manyPins ? PATNA_BOUNDS : undefined,
          // Keep the zoomed-out globe large enough to read the night side.
          minZoom: manyPins ? 1.6 : undefined,
          interactive: pannable,
          // Map data attribution is required by Amazon Location's data providers.
          attributionControl: { compact: true },
        });
        if (manyPins) map.once("style.load", () => addNightGlobe(map));
        if (manyPins) {
          // Overlays such as the map legend fade out while the camera shows the whole globe.
          const far = () => map.getContainer().toggleAttribute("data-far", map.getZoom() < FAR_ZOOM);
          map.on("zoom", far);
          far();
        }
        if (manyPins) {
          map.once("load", () => {
            map.addSource(LINES, { type: "geojson", data: lineData(linesRef.current ?? []) });
            map.addLayer({ id: `${LINES}-solid`, type: "line", source: LINES, filter: ["==", ["get", "dashed"], 0],
              paint: { "line-color": ["get", "color"], "line-width": 3, "line-opacity": 0.9 } });
            map.addLayer({ id: `${LINES}-dashed`, type: "line", source: LINES, filter: ["==", ["get", "dashed"], 1],
              paint: { "line-color": ["get", "color"], "line-width": 3, "line-opacity": 0.9, "line-dasharray": [2, 1.5] } });
            syncLinesRef.current = () => {
              const src = map.getSource(LINES) as { setData?: (d: unknown) => void } | undefined;
              src?.setData?.(lineData(linesRef.current ?? []));
            };
          });
        }
        let fitted = false;
        const mk = new maplibregl.Marker({ color: "#8b9cff" });
        markerRef.current = mk;
        if (initial.current) mk.setLngLat([initial.current.lng, initial.current.lat]).addTo(map);
        let drawn: MarkerLike[] = [];
        syncRef.current = () => {
          drawn.forEach((m) => m.remove());
          const all = pinsRef.current ?? [];
          if (!fitted && all.length > 1) {
            fitted = true;
            const lngs = all.map((p) => p.lng), lats = all.map((p) => p.lat);
            map.fitBounds([[Math.min(...lngs), Math.min(...lats)], [Math.max(...lngs), Math.max(...lats)]],
              { padding: 40, maxZoom: 14, animate: false });
          }
          drawn = all.map((p) => {
            const node = document.createElement("button");
            node.type = "button";
            node.className = `gm-pin gm-pin-${p.kind}${p.selected ? " gm-pin-selected" : ""}${p.dim ? " gm-pin-dim" : ""}`;
            node.style.background = p.color;
            // Cases on top of volunteers on top of shelters: a case at a shelter must stay clickable.
            node.style.zIndex = p.kind === "case" ? "3" : p.kind === "volunteer" ? "2" : "1";
            if (p.ring) node.style.boxShadow = `0 0 0 3px ${p.ring}, 0 0 12px 2px ${p.ring}`;
            node.setAttribute("aria-label", p.details?.length ? `${p.label}. ${p.details.join(". ")}` : p.label);
            node.addEventListener("click", (ev) => { ev.stopPropagation(); p.onSelect?.(p.id); });
            // Hover/focus card built with textContent only (no HTML from data).
            let card: { remove: () => void } | null = null;
            const show = () => {
              if (card) return;
              const box = document.createElement("div");
              const h = document.createElement("strong");
              h.textContent = p.title ?? p.label;
              box.append(h);
              (p.details ?? []).forEach((line, i) => {
                const d = document.createElement("div");
                d.className = "gm-map-card-row";
                if (i === 0 && p.dot) {
                  const dot = document.createElement("span");
                  dot.className = "gm-map-card-dot";
                  dot.style.background = p.dot;
                  d.append(dot);
                }
                d.append(document.createTextNode(line));
                box.append(d);
              });
              card = new maplibregl.Popup({ closeButton: false, closeOnClick: false, offset: 12, anchor: "top", className: "gm-map-card", maxWidth: "300px" })
                .setLngLat([p.lng, p.lat]).setDOMContent(box).addTo(map);
            };
            const hide = () => { card?.remove(); card = null; };
            node.addEventListener("mouseenter", show);
            node.addEventListener("mouseleave", hide);
            node.addEventListener("focus", show);
            node.addEventListener("blur", hide);
            const marker = new maplibregl.Marker({ element: node }).setLngLat([p.lng, p.lat]).addTo(map);
            return { remove: () => { hide(); marker.remove(); } };
          });
        };
        syncRef.current();
        if (interactive) {
          map.on("click", (e) => {
            const p = clampToPatna({ lat: e.lngLat.lat, lng: e.lngLat.lng });
            mk.setLngLat([p.lng, p.lat]).addTo(map);
            pickRef.current?.(p);
          });
        }
        const onKey = (e: KeyboardEvent) => {
          const shot = cameraShortcut(e);
          if (!shot) return;
          map.stop();
          if (shot === "globe") {
            map.flyTo({ ...GLOBE_VIEW, bearing: 0, pitch: 0, duration: 4000, curve: 1.2, essential: true });
            return;
          }
          const all = pinsRef.current ?? [];
          const lngs = all.map((p) => p.lng), lats = all.map((p) => p.lat);
          const cam = all.length > 1
            ? map.cameraForBounds([[Math.min(...lngs), Math.min(...lats)], [Math.max(...lngs), Math.max(...lats)]], { padding: 40, maxZoom: 14 })
            : undefined;
          map.flyTo({ center: [PATNA_CENTER.lng, PATNA_CENTER.lat], zoom: 12, ...cam, bearing: 0, pitch: 0, duration: 5000, curve: 1.4, essential: true });
        };
        if (manyPins && shortcuts) window.addEventListener("keydown", onKey);
        cleanup = () => {
          window.removeEventListener("keydown", onKey);
          syncRef.current = () => {}; syncLinesRef.current = () => {}; map.remove();
        };
      } catch {
        // WebGL or network unavailable: the static fallback text stays visible.
      }
    })();
    return () => {
      cancelled = true;
      cleanup();
    };
  }, [interactive, manyPins, shortcuts]);

  useEffect(() => {
    pinsRef.current = pins;
    syncRef.current();
  }, [pins]);

  useEffect(() => {
    linesRef.current = lines;
    syncLinesRef.current();
  }, [lines]);

  return (
    <div
      ref={el}
      className="gm-map"
      style={{ height }}
      role="img"
      aria-label={marker ? `${label}: ${marker.lat.toFixed(4)}, ${marker.lng.toFixed(4)}` : label}
    >
      {pins && <span className="gm-map-fallback">{pins.length} pins</span>}
      {marker && <span className="gm-map-fallback">{marker.lat.toFixed(4)}, {marker.lng.toFixed(4)}</span>}
    </div>
  );
}
