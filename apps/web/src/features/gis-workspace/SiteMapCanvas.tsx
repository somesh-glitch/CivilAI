import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { PointerEvent, WheelEvent } from "react";
import { Compass, Globe, Map as MapIcon, Maximize2, Minus, Plus } from "lucide-react";
import type { GisFeature } from "./types";

interface SiteMapCanvasProps {
  features: GisFeature[];
  selectedFeatureId: string | null;
  onSelectFeature: (featureId: string | null) => void;
}

const TILE_SIZE = 256;
const MIN_ZOOM = 2;
const MAX_ZOOM = 21;
const DEFAULT_CENTER: [number, number] = [77.5946, 12.9716]; // Fallback viewport only when empty
const DEFAULT_ZOOM = 14;

function clampLat(lat: number): number {
  return Math.max(-85.05112878, Math.min(85.05112878, lat));
}

function lonLatToWorld(lon: number, lat: number, zoom: number): [number, number] {
  const scale = TILE_SIZE * Math.pow(2, zoom);
  const x = ((lon + 180) / 360) * scale;
  const sinLat = Math.sin((clampLat(lat) * Math.PI) / 180);
  const y = (0.5 - Math.log((1 + sinLat) / (1 - sinLat)) / (4 * Math.PI)) * scale;
  return [x, y];
}

function worldToLonLat(x: number, y: number, zoom: number): [number, number] {
  const scale = TILE_SIZE * Math.pow(2, zoom);
  const lon = (x / scale) * 360 - 180;
  const n = Math.PI - (2 * Math.PI * y) / scale;
  const lat = (180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)));
  return [lon, lat];
}

function collectCoords(geometry: { type: string; coordinates: unknown }, out: Array<[number, number]>): void {
  const coords = geometry.coordinates;
  if (!Array.isArray(coords)) return;

  const visit = (node: unknown) => {
    if (!Array.isArray(node)) return;
    if (node.length >= 2 && typeof node[0] === "number" && typeof node[1] === "number") {
      out.push([node[0], node[1]]);
    } else {
      for (const child of node) visit(child);
    }
  };
  visit(coords);
}

function ringsToSvgPath(
  rings: number[][][],
  project: (lon: number, lat: number) => [number, number],
): string {
  const parts: string[] = [];
  for (const ring of rings) {
    if (!Array.isArray(ring) || ring.length < 2) continue;
    ring.forEach((pt, idx) => {
      const [sx, sy] = project(pt[0], pt[1]);
      parts.push(`${idx === 0 ? "M" : "L"}${sx.toFixed(1)},${sy.toFixed(1)}`);
    });
    parts.push("Z");
  }
  return parts.join(" ");
}

function geometryToSvgPath(
  geometry: { type: string; coordinates: unknown },
  project: (lon: number, lat: number) => [number, number],
): string {
  if (geometry.type === "Polygon" && Array.isArray(geometry.coordinates)) {
    return ringsToSvgPath(geometry.coordinates as number[][][], project);
  }
  if (geometry.type === "MultiPolygon" && Array.isArray(geometry.coordinates)) {
    return (geometry.coordinates as number[][][][])
      .map((poly) => ringsToSvgPath(poly, project))
      .join(" ");
  }
  return "";
}

function featureCentroid(geometry: { type: string; coordinates: unknown }): [number, number] | null {
  const pts: Array<[number, number]> = [];
  collectCoords(geometry, pts);
  if (pts.length === 0) return null;
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const [x, y] of pts) {
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
  }
  return [0.5 * (minX + maxX), 0.5 * (minY + maxY)];
}

function computeNiceScaleMeters(metersPerPixel: number): { label: string; widthPx: number } {
  const targetMeters = metersPerPixel * 110;
  const steps = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 50000, 100000];
  let chosen = steps[steps.length - 1];
  for (const s of steps) {
    if (s >= targetMeters * 0.5) {
      chosen = s;
      break;
    }
  }
  const widthPx = Math.max(36, Math.min(180, chosen / metersPerPixel));
  const label = chosen >= 1000 ? `${chosen / 1000} km` : `${chosen} m`;
  return { label, widthPx };
}

export function SiteMapCanvas({ features, selectedFeatureId, onSelectFeature }: SiteMapCanvasProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 720, height: 480 });
  const [center, setCenter] = useState<[number, number]>(DEFAULT_CENTER);
  const [zoom, setZoom] = useState<number>(DEFAULT_ZOOM);
  const [showOsmTiles, setShowOsmTiles] = useState(false);
  const [tileErrors, setTileErrors] = useState(0);
  const [cursorLonLat, setCursorLonLat] = useState<[number, number] | null>(null);
  const dragRef = useRef<{ startX: number; startY: number; startCenterWorld: [number, number] } | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const updateSize = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        setSize({ width: rect.width, height: rect.height });
      }
    };
    updateSize();
    if (typeof ResizeObserver !== "undefined") {
      const obs = new ResizeObserver(updateSize);
      obs.observe(el);
      return () => obs.disconnect();
    }
    return undefined;
  }, []);

  const fitToFeatures = useCallback(() => {
    const pts: Array<[number, number]> = [];
    for (const f of features) {
      collectCoords(f.geometry, pts);
    }
    if (pts.length === 0) {
      setCenter(DEFAULT_CENTER);
      setZoom(DEFAULT_ZOOM);
      return;
    }
    let minLon = Infinity;
    let maxLon = -Infinity;
    let minLat = Infinity;
    let maxLat = -Infinity;
    for (const [lon, lat] of pts) {
      if (lon < minLon) minLon = lon;
      if (lon > maxLon) maxLon = lon;
      if (lat < minLat) minLat = lat;
      if (lat > maxLat) maxLat = lat;
    }
    const cLon = 0.5 * (minLon + maxLon);
    const cLat = 0.5 * (minLat + maxLat);
    setCenter([cLon, cLat]);

    const padW = Math.max(120, size.width * 0.72);
    const padH = Math.max(120, size.height * 0.72);
    let bestZoom = 18;
    for (let z = MAX_ZOOM; z >= MIN_ZOOM; z -= 0.5) {
      const [x0, y0] = lonLatToWorld(minLon, maxLat, z);
      const [x1, y1] = lonLatToWorld(maxLon, minLat, z);
      const spanX = Math.abs(x1 - x0);
      const spanY = Math.abs(y1 - y0);
      if (spanX <= padW && spanY <= padH) {
        bestZoom = Math.min(20, z);
        break;
      }
    }
    setZoom(bestZoom);
  }, [features, size.height, size.width]);

  const featureKey = useMemo(() => features.map((f) => f.id ?? f.properties.name).join("|"), [features]);
  useEffect(() => {
    if (features.length > 0) {
      fitToFeatures();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [featureKey]);

  const centerWorld = lonLatToWorld(center[0], center[1], zoom);

  const project = useCallback(
    (lon: number, lat: number): [number, number] => {
      const [wx, wy] = lonLatToWorld(lon, lat, zoom);
      return [wx - centerWorld[0] + size.width / 2, wy - centerWorld[1] + size.height / 2];
    },
    [centerWorld, size.height, size.width, zoom],
  );

  // Tile coordinates (when optional OSM basemap is enabled)
  const tileZoom = Math.max(MIN_ZOOM, Math.min(19, Math.round(zoom)));
  const tileElements = useMemo(() => {
    if (!showOsmTiles) return [];
    const maxTile = Math.pow(2, tileZoom);
    const [cwX, cwY] = lonLatToWorld(center[0], center[1], tileZoom);
    const scaleFactor = Math.pow(2, zoom - tileZoom);
    const halfW = size.width / 2 / scaleFactor;
    const halfH = size.height / 2 / scaleFactor;

    const minTx = Math.floor((cwX - halfW) / TILE_SIZE);
    const maxTx = Math.floor((cwX + halfW) / TILE_SIZE);
    const minTy = Math.max(0, Math.floor((cwY - halfH) / TILE_SIZE));
    const maxTy = Math.min(maxTile - 1, Math.floor((cwY + halfH) / TILE_SIZE));

    const tiles: Array<{ key: string; url: string; x: number; y: number; size: number }> = [];
    let count = 0;
    for (let tx = minTx; tx <= maxTx; tx += 1) {
      for (let ty = minTy; ty <= maxTy; ty += 1) {
        if (count++ > 36) break;
        const wrappedX = ((tx % maxTile) + maxTile) % maxTile;
        const screenX = (tx * TILE_SIZE - cwX) * scaleFactor + size.width / 2;
        const screenY = (ty * TILE_SIZE - cwY) * scaleFactor + size.height / 2;
        tiles.push({
          key: `${tileZoom}-${tx}-${ty}`,
          url: `https://tile.openstreetmap.org/${tileZoom}/${wrappedX}/${ty}.png`,
          x: screenX,
          y: screenY,
          size: TILE_SIZE * scaleFactor + 0.5,
        });
      }
    }
    return tiles;
  }, [center, showOsmTiles, size.height, size.width, tileZoom, zoom]);

  const metersPerPixel =
    (156543.03392 * Math.cos((clampLat(center[1]) * Math.PI) / 180)) / Math.pow(2, zoom);
  const scaleBar = computeNiceScaleMeters(Math.max(metersPerPixel, 0.001));

  function handlePointerDown(e: PointerEvent<SVGSVGElement>) {
    if (e.button !== 0) return;
    dragRef.current = {
      startX: e.clientX,
      startY: e.clientY,
      startCenterWorld: centerWorld,
    };
  }

  function handlePointerMove(e: PointerEvent<SVGSVGElement>) {
    const rect = containerRef.current?.getBoundingClientRect();
    if (rect) {
      const sx = e.clientX - rect.left;
      const sy = e.clientY - rect.top;
      const wx = centerWorld[0] + (sx - size.width / 2);
      const wy = centerWorld[1] + (sy - size.height / 2);
      setCursorLonLat(worldToLonLat(wx, wy, zoom));
    }

    if (!dragRef.current) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    const nextWorldX = dragRef.current.startCenterWorld[0] - dx;
    const nextWorldY = dragRef.current.startCenterWorld[1] - dy;
    setCenter(worldToLonLat(nextWorldX, nextWorldY, zoom));
  }

  function handlePointerUp() {
    dragRef.current = null;
  }

  function handleWheel(e: WheelEvent<HTMLDivElement>) {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 0.5 : -0.5;
    setZoom((z) => Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, z + delta)));
  }

  // Render parcels below footprints for crisp visual hierarchy
  const orderedFeatures = useMemo(() => {
    const parcels = features.filter((f) => f.properties.feature_type === "parcel");
    const footprints = features.filter((f) => f.properties.feature_type !== "parcel");
    return [...parcels, ...footprints];
  }, [features]);

  return (
    <div
      ref={containerRef}
      onWheel={handleWheel}
      className="relative h-[480px] w-full select-none overflow-hidden rounded-xl border border-slate-800 bg-[#0b1220]"
    >
      {/* Background engineering grid when offline or OSM disabled */}
      <div
        className="pointer-events-none absolute inset-0 opacity-30"
        style={{
          backgroundImage:
            "linear-gradient(to right, rgba(56,189,248,0.16) 1px, transparent 1px), linear-gradient(to bottom, rgba(56,189,248,0.16) 1px, transparent 1px)",
          backgroundSize: "48px 48px",
        }}
      />

      {/* Optional OpenStreetMap raster tiles (OFF by default for offline reliability) */}
      {showOsmTiles && (
        <div className="pointer-events-none absolute inset-0">
          {tileElements.map((t) => (
            <img
              key={t.key}
              src={t.url}
              alt=""
              width={t.size}
              height={t.size}
              onError={() => setTileErrors((c) => c + 1)}
              className="absolute opacity-60 brightness-75 contrast-110"
              style={{ left: t.x, top: t.y, width: t.size, height: t.size }}
            />
          ))}
        </div>
      )}

      {/* Interactive SVG Vector Overlay */}
      <svg
        role="img"
        aria-label="Interactive site boundary map"
        width={size.width}
        height={size.height}
        viewBox={`0 0 ${size.width} ${size.height}`}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerLeave={handlePointerUp}
        className="relative z-10 h-full w-full cursor-grab active:cursor-grabbing"
      >
        <defs>
          <pattern id="demoHatch" width="10" height="10" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
            <line x1="0" y1="0" x2="0" y2="10" stroke="rgba(245,158,11,0.28)" strokeWidth="3" />
          </pattern>
        </defs>

        {orderedFeatures.map((feat, idx) => {
          const id = feat.id ?? `feat-${idx}`;
          const isSelected = id === selectedFeatureId;
          const isParcel = feat.properties.feature_type === "parcel";
          const isDemo = Boolean(feat.properties.is_synthetic_demo) || feat.properties.data_origin === "SYNTHETIC_DEMO";
          const d = geometryToSvgPath(feat.geometry, project);
          if (!d) return null;

          let fill = "rgba(16,185,129,0.20)";
          let stroke = isSelected ? "#f8fafc" : "#10b981";
          let dash: string | undefined;

          if (isParcel) {
            if (isDemo) {
              fill = "url(#demoHatch)";
              stroke = isSelected ? "#fef3c7" : "#f59e0b";
              dash = "7 4";
            }
          } else {
            if (feat.properties.is_within_parcel === false) {
              fill = "rgba(244,63,94,0.34)";
              stroke = isSelected ? "#fff1f2" : "#fb7185";
            } else if (feat.properties.is_within_setbacks === false) {
              fill = "rgba(245,158,11,0.34)";
              stroke = isSelected ? "#fef3c7" : "#fbbf24";
            } else {
              fill = "rgba(56,189,248,0.32)";
              stroke = isSelected ? "#f0f9ff" : "#38bdf8";
            }
          }

          const centroid = featureCentroid(feat.geometry);
          const labelPos = centroid ? project(centroid[0], centroid[1]) : null;

          return (
            <g
              key={id}
              data-testid={`map-feature-${id}`}
              className="cursor-pointer"
              onClick={(e) => {
                e.stopPropagation();
                onSelectFeature(id);
              }}
            >
              <path
                d={d}
                fill={fill}
                fillRule="evenodd"
                stroke={stroke}
                strokeWidth={isSelected ? 3 : isParcel ? 2.2 : 1.8}
                strokeDasharray={dash}
              />
              {labelPos && (
                <g transform={`translate(${labelPos[0]}, ${labelPos[1]})`} className="pointer-events-none">
                  <text
                    textAnchor="middle"
                    y={isDemo && isParcel ? -4 : 3}
                    fill={isDemo && isParcel ? "#fcd34d" : "#e2e8f0"}
                    fontSize="11"
                    fontWeight="600"
                    style={{ paintOrder: "stroke", stroke: "rgba(2,6,23,0.9)", strokeWidth: 3 }}
                  >
                    {feat.properties.name}
                  </text>
                  {isDemo && isParcel && (
                    <text
                      textAnchor="middle"
                      y={10}
                      fill="#f59e0b"
                      fontSize="9"
                      fontWeight="700"
                      style={{ paintOrder: "stroke", stroke: "rgba(2,6,23,0.95)", strokeWidth: 3 }}
                    >
                      SYNTHETIC DEMO
                    </text>
                  )}
                </g>
              )}
            </g>
          );
        })}
      </svg>

      {/* Empty State Overlay */}
      {features.length === 0 && (
        <div className="pointer-events-none absolute inset-0 z-20 flex flex-col items-center justify-center gap-2 p-6 text-center">
          <MapIcon className="h-9 w-9 text-slate-600" />
          <p className="text-sm font-medium text-slate-200">No Site Boundaries Imported Yet</p>
          <p className="max-w-sm text-xs text-slate-400">
            Import a GeoJSON, GeoPackage (.gpkg), zipped Shapefile (.zip), or KML site boundary — or explicitly load the
            labeled demonstration dataset — to display it here.
          </p>
        </div>
      )}

      {/* Top-Left Legend */}
      <div className="absolute left-3 top-3 z-20 space-y-1.5 rounded-lg border border-slate-700/80 bg-slate-950/85 px-3 py-2 text-[10px] text-slate-300 backdrop-blur">
        <div className="flex items-center gap-2">
          <span className="inline-block h-2.5 w-4 rounded-sm border border-emerald-400 bg-emerald-500/25" />
          <span>Actual Imported Parcel</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="inline-block h-2.5 w-4 rounded-sm border border-dashed border-amber-400 bg-amber-500/20" />
          <span>Synthetic Demo Parcel</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="inline-block h-2.5 w-4 rounded-sm border border-sky-400 bg-sky-500/30" />
          <span>Footprint (OK) / <span className="text-amber-300">Setback</span> / <span className="text-rose-300">Outside</span></span>
        </div>
      </div>

      {/* Top-Right Controls */}
      <div className="absolute right-3 top-3 z-20 flex flex-col gap-1.5">
        <button
          type="button"
          title="Zoom in"
          onClick={() => setZoom((z) => Math.min(MAX_ZOOM, z + 1))}
          className="flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-950/90 text-slate-200 hover:bg-slate-800"
        >
          <Plus className="h-4 w-4" />
        </button>
        <button
          type="button"
          title="Zoom out"
          onClick={() => setZoom((z) => Math.max(MIN_ZOOM, z - 1))}
          className="flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-950/90 text-slate-200 hover:bg-slate-800"
        >
          <Minus className="h-4 w-4" />
        </button>
        <button
          type="button"
          title="Fit to site bounds"
          onClick={fitToFeatures}
          className="flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-950/90 text-slate-200 hover:bg-slate-800"
        >
          <Maximize2 className="h-3.5 w-3.5" />
        </button>
        <button
          type="button"
          title="Toggle OpenStreetMap reference tiles (requires internet)"
          onClick={() => {
            setTileErrors(0);
            setShowOsmTiles((v) => !v);
          }}
          className={`flex h-8 w-8 items-center justify-center rounded-lg border text-xs transition ${
            showOsmTiles
              ? "border-sky-500/70 bg-sky-950/90 text-sky-200"
              : "border-slate-700 bg-slate-950/90 text-slate-400 hover:bg-slate-800 hover:text-slate-200"
          }`}
        >
          <Globe className="h-4 w-4" />
        </button>
      </div>

      {/* Bottom-Left Scale Bar & North Arrow */}
      <div className="absolute bottom-3 left-3 z-20 flex items-center gap-3 rounded-lg border border-slate-700/80 bg-slate-950/85 px-3 py-1.5 text-[10px] text-slate-300 backdrop-blur">
        <div className="flex items-center gap-1 text-slate-200">
          <Compass className="h-3.5 w-3.5 text-sky-400" />
          <span className="font-semibold">N</span>
        </div>
        <div className="flex flex-col items-center">
          <div className="h-1.5 border-b-2 border-l-2 border-r-2 border-slate-200" style={{ width: `${scaleBar.widthPx}px` }} />
          <span className="mt-0.5 font-mono text-[10px]">{scaleBar.label}</span>
        </div>
        <span className="border-l border-slate-800 pl-2 font-mono text-slate-400">
          Display: EPSG:4326 / Web Mercator
        </span>
      </div>

      {/* Bottom-Right Coordinates & Attribution */}
      <div className="absolute bottom-3 right-3 z-20 flex flex-col items-end gap-1 text-[10px]">
        <div className="rounded-lg border border-slate-700/80 bg-slate-950/85 px-2.5 py-1 font-mono text-slate-200 backdrop-blur">
          {cursorLonLat
            ? `Lon ${cursorLonLat[0].toFixed(6)}, Lat ${cursorLonLat[1].toFixed(6)} · Z${zoom.toFixed(1)}`
            : `Center ${center[0].toFixed(5)}, ${center[1].toFixed(5)} · Z${zoom.toFixed(1)}`}
        </div>
        {showOsmTiles && (
          <div className="rounded bg-slate-950/80 px-2 py-0.5 text-[9px] text-slate-400">
            {tileErrors > 0
              ? "OSM tiles unreachable offline — showing vector grid"
              : "© OpenStreetMap contributors"}
          </div>
        )}
      </div>
    </div>
  );
}
