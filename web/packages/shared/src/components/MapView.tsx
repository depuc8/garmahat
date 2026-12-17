import { useEffect, useRef } from "react";
import { PATNA_BOUNDS, PATNA_CENTER, clampToPatna } from "../patna";

// The ONLY file that touches MapLibre. Swap this for Amazon Location later.
// Free demo style for now (no key).
const DEMO_STYLE = "https://demotiles.maplibre.org/style.json";

export interface MapViewProps {
  marker?: { lat: number; lng: number };
  /** When set, the map is interactive: clicking picks a point (clamped to Patna). */
  onPick?: (p: { lat: number; lng: number }) => void;
  height?: number;
  label?: string;
}

export function MapView({ marker, onPick, height = 120, label = "Map" }: MapViewProps) {
  const el = useRef<HTMLDivElement>(null);
  const pickRef = useRef(onPick);
  useEffect(() => { pickRef.current = onPick; });
  const interactive = onPick !== undefined;
  const markerRef = useRef<{ setLngLat: (l: [number, number]) => unknown } | null>(null);
  const initial = useRef(marker);

  useEffect(() => {
    let cancelled = false;
    let cleanup = () => {};
    void (async () => {
      try {
        const [maplibregl] = await Promise.all([import("maplibre-gl"), import("maplibre-gl/dist/maplibre-gl.css")]);
        if (cancelled || !el.current) return;
        const start = initial.current ?? PATNA_CENTER;
        const map = new maplibregl.Map({
          container: el.current,
          style: DEMO_STYLE,
          center: [start.lng, start.lat],
          zoom: interactive ? 11 : 13,
          maxBounds: interactive ? PATNA_BOUNDS : undefined,
          interactive,
          attributionControl: interactive ? undefined : false,
        });
        const mk = new maplibregl.Marker({ color: "#8b9cff" });
        markerRef.current = mk;
        if (initial.current) mk.setLngLat([initial.current.lng, initial.current.lat]).addTo(map);
        if (interactive) {
          map.on("click", (e) => {
            const p = clampToPatna({ lat: e.lngLat.lat, lng: e.lngLat.lng });
            mk.setLngLat([p.lng, p.lat]).addTo(map);
            pickRef.current?.(p);
          });
        }
        cleanup = () => map.remove();
      } catch {
        // WebGL or network unavailable: the static fallback text stays visible.
      }
    })();
    return () => {
      cancelled = true;
      cleanup();
    };
  }, [interactive]);

  return (
    <div
      ref={el}
      className="gm-map"
      style={{ height }}
      role="img"
      aria-label={marker ? `${label}: ${marker.lat.toFixed(4)}, ${marker.lng.toFixed(4)}` : label}
    >
      {marker && <span className="gm-map-fallback">{marker.lat.toFixed(4)}, {marker.lng.toFixed(4)}</span>}
    </div>
  );
}
