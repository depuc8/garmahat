import { useEffect, useRef } from "react";
import { mapStyleFromEnv } from "../mapStyle";
import { PATNA_BOUNDS, PATNA_CENTER, clampToPatna } from "../patna";

// The ONLY file that touches MapLibre. Swap this for Amazon Location later.
// Base style: VITE_MAP_STYLE_URL (Amazon Location) when set, otherwise a plain offline style (no external tiles).

export interface MapPin {
  id: string;
  lat: number;
  lng: number;
  color: string;
  /** "case" renders a teardrop-ish pin, "volunteer" a small dot, "shelter" a square. */
  kind: "case" | "volunteer" | "shelter";
  /** Accessible name, also shown as a tooltip. */
  label: string;
  selected?: boolean;
  onSelect?: (id: string) => void;
}

export interface MapViewProps {
  /** Many-pin mode used by the dashboard (cases, volunteers, shelters). */
  pins?: MapPin[];
  marker?: { lat: number; lng: number };
  /** When set, the map is interactive: clicking picks a point (clamped to Patna). */
  onPick?: (p: { lat: number; lng: number }) => void;
  height?: number | string;
  label?: string;
}

type MarkerLike = { remove: () => unknown };

export function MapView({ marker, pins, onPick, height = 120, label = "Map" }: MapViewProps) {
  const el = useRef<HTMLDivElement>(null);
  const pickRef = useRef(onPick);
  useEffect(() => { pickRef.current = onPick; });
  const interactive = onPick !== undefined;
  const manyPins = pins !== undefined;
  const markerRef = useRef<{ setLngLat: (l: [number, number]) => unknown } | null>(null);
  const initial = useRef(marker);
  const pinsRef = useRef(pins);
  const syncRef = useRef<() => void>(() => {});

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
          maxBounds: pannable ? PATNA_BOUNDS : undefined,
          interactive: pannable,
          // Map data attribution is required by Amazon Location's data providers.
          attributionControl: { compact: true },
        });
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
            node.className = `gm-pin gm-pin-${p.kind}${p.selected ? " gm-pin-selected" : ""}`;
            node.style.background = p.color;
            node.title = p.label;
            node.setAttribute("aria-label", p.label);
            node.addEventListener("click", (ev) => { ev.stopPropagation(); p.onSelect?.(p.id); });
            return new maplibregl.Marker({ element: node }).setLngLat([p.lng, p.lat]).addTo(map);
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
        cleanup = () => { syncRef.current = () => {}; map.remove(); };
      } catch {
        // WebGL or network unavailable: the static fallback text stays visible.
      }
    })();
    return () => {
      cancelled = true;
      cleanup();
    };
  }, [interactive, manyPins]);

  useEffect(() => {
    pinsRef.current = pins;
    syncRef.current();
  }, [pins]);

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
