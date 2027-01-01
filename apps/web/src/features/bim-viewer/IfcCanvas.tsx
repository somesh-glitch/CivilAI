import { Component, useEffect, useMemo, useRef, useState } from "react";
import type { ErrorInfo, ReactNode } from "react";
import { Canvas, useThree } from "@react-three/fiber";
import type { ThreeEvent } from "@react-three/fiber";
import { Grid, Line, OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import { AlertTriangle, Box, Eye, EyeOff, Layers, Loader2, RefreshCw, RotateCcw } from "lucide-react";
import type { BimElement, IfcGridMetadata } from "./types";

const DEFAULT_WASM_PATH = "/wasm/";

const CATEGORY_COLORS: Record<string, string> = {
  IFCCOLUMN: "#38bdf8",
  IFCBEAM: "#f59e0b",
  IFCSLAB: "#94a3b8",
  IFCWALL: "#cbd5e1",
  IFCWALLSTANDARDCASE: "#cbd5e1",
  IFCFOOTING: "#64748b",
  IFCSTAIR: "#a78bfa",
  IFCROOF: "#fb7185",
  IFCDOOR: "#34d399",
  IFCWINDOW: "#67e8f9",
  IFCMEMBER: "#fbbf24",
  IFCPLATE: "#9ca3af",
};

interface ExtractedMesh {
  key: string;
  expressId: number;
  globalId: string | null;
  ifcClass: string;
  geometry: THREE.BufferGeometry;
  color: string;
  opacity: number;
}

export interface IfcCanvasProps {
  ifcBuffer: ArrayBuffer | null;
  selectedGlobalId: string | null;
  onSelectGlobalId?: (globalId: string | null) => void;
  elements?: BimElement[];
  grids?: IfcGridMetadata[];
  wasmPath?: string;
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

class CanvasErrorBoundary extends Component<{ children: ReactNode }, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error.message || "WebGL rendering context failed to initialize.",
    };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo): void {
    // Handled via fallback UI state without crashing the workspace.
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="flex h-full min-h-[360px] flex-col items-center justify-center gap-3 rounded-xl border border-amber-500/40 bg-slate-950/90 p-6 text-center"
        >
          <AlertTriangle className="h-8 w-8 text-amber-400" />
          <div className="space-y-1">
            <h3 className="text-sm font-semibold text-slate-100">3D WebGL Viewer Unavailable</h3>
            <p className="max-w-md text-xs text-slate-400">
              {this.state.message} You can still inspect all parsed elements and properties in the Elements Table and
              Element Dossier.
            </p>
          </div>
          <button
            type="button"
            onClick={() => this.setState({ hasError: false, message: "" })}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Retry 3D Viewer
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

function resolveColor(
  ifcClass: string,
  r: number,
  g: number,
  b: number,
  a: number,
  hasColor: boolean,
): { color: string; opacity: number } {
  const mapped = CATEGORY_COLORS[ifcClass.toUpperCase()];
  if (mapped) {
    return { color: mapped, opacity: ifcClass.toUpperCase() === "IFCWINDOW" ? 0.5 : 1 };
  }
  if (hasColor) {
    const col = new THREE.Color(r, g, b);
    return { color: `#${col.getHexString()}`, opacity: Math.min(1, Math.max(0.25, a)) };
  }
  return { color: "#94a3b8", opacity: 1 };
}

function friendlyClassLabel(ifcClass: string): string {
  const clean = ifcClass.replace(/^Ifc/i, "");
  return clean || ifcClass;
}

function buildBufferGeometry(
  verts: Float32Array,
  indices: Uint32Array,
  flatTransform: number[],
): THREE.BufferGeometry | null {
  const vertexCount = Math.floor(verts.length / 6);
  if (vertexCount === 0 || indices.length === 0) return null;

  const positions = new Float32Array(vertexCount * 3);
  const normals = new Float32Array(vertexCount * 3);

  for (let i = 0; i < vertexCount; i += 1) {
    const vIdx = i * 6;
    const pIdx = i * 3;
    positions[pIdx] = verts[vIdx];
    positions[pIdx + 1] = verts[vIdx + 1];
    positions[pIdx + 2] = verts[vIdx + 2];
    normals[pIdx] = verts[vIdx + 3];
    normals[pIdx + 1] = verts[vIdx + 4];
    normals[pIdx + 2] = verts[vIdx + 5];
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
  geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(indices), 1));

  if (flatTransform.length === 16) {
    const matrix = new THREE.Matrix4();
    matrix.fromArray(flatTransform);
    geometry.applyMatrix4(matrix);
  }

  geometry.computeBoundingSphere();
  geometry.computeBoundingBox();
  return geometry;
}

function CameraAutoFit({
  meshes,
  resetCounter,
}: {
  meshes: ExtractedMesh[];
  resetCounter: number;
}) {
  const { camera } = useThree();
  const controlsRef = useRef<React.ComponentRef<typeof OrbitControls>>(null);

  const bounds = useMemo(() => {
    if (meshes.length === 0) return null;
    const box = new THREE.Box3();
    for (const mesh of meshes) {
      if (mesh.geometry.boundingBox) {
        box.union(mesh.geometry.boundingBox);
      }
    }
    if (box.isEmpty()) return null;
    const rot = new THREE.Matrix4().makeRotationX(-Math.PI / 2);
    box.applyMatrix4(rot);
    const center = new THREE.Vector3();
    const size = new THREE.Vector3();
    box.getCenter(center);
    box.getSize(size);
    const maxDim = Math.max(size.x, size.y, size.z, 5);
    return { center, maxDim };
  }, [meshes]);

  useEffect(() => {
    if (!bounds) return;
    const { center, maxDim } = bounds;
    const dist = maxDim * 1.45;
    camera.position.set(center.x + dist * 0.75, center.y + dist * 0.6, center.z + dist * 0.85);
    camera.near = Math.max(0.05, maxDim / 500);
    camera.far = Math.max(500, maxDim * 25);
    camera.updateProjectionMatrix();
    if (controlsRef.current) {
      controlsRef.current.target.copy(center);
      controlsRef.current.update();
    }
  }, [bounds, camera, resetCounter]);

  return <OrbitControls ref={controlsRef} makeDefault enableDamping dampingFactor={0.08} enablePan enableRotate enableZoom />;
}

function StructuralGridLines({
  grids,
  coordMatrix,
}: {
  grids: IfcGridMetadata[];
  coordMatrix: number[] | null;
}) {
  const segments = useMemo(() => {
    const out: Array<{ key: string; points: [number, number, number][]; color: string }> = [];
    for (const grid of grids) {
      for (const axis of grid.u_axes ?? []) {
        if (axis.start && axis.end) {
          out.push({
            key: `u-${grid.global_id}-${axis.tag}`,
            points: [
              [axis.start[0], axis.start[1], 0.02],
              [axis.end[0], axis.end[1], 0.02],
            ],
            color: "#38bdf8",
          });
        }
      }
      for (const axis of grid.v_axes ?? []) {
        if (axis.start && axis.end) {
          out.push({
            key: `v-${grid.global_id}-${axis.tag}`,
            points: [
              [axis.start[0], axis.start[1], 0.02],
              [axis.end[0], axis.end[1], 0.02],
            ],
            color: "#fbbf24",
          });
        }
      }
    }
    return out;
  }, [grids]);

  const mat = useMemo(() => {
    if (!coordMatrix || coordMatrix.length !== 16) return null;
    const m = new THREE.Matrix4();
    m.fromArray(coordMatrix);
    return m;
  }, [coordMatrix]);

  if (segments.length === 0) return null;
  return (
    <group matrixAutoUpdate={!mat} matrix={mat ?? undefined}>
      {segments.map((seg) => (
        <Line key={seg.key} points={seg.points} color={seg.color} lineWidth={1.5} dashed dashSize={0.5} gapSize={0.25} />
      ))}
    </group>
  );
}

interface IfcSceneProps {
  allMeshes: ExtractedMesh[];
  visibleMeshes: ExtractedMesh[];
  selectedGlobalId: string | null;
  onSelectGlobalId?: (globalId: string | null) => void;
  grids: IfcGridMetadata[];
  coordMatrix: number[] | null;
  showStructuralGrid: boolean;
  translucentSlabs: boolean;
  resetCounter: number;
}

function IfcScene({
  allMeshes,
  visibleMeshes,
  selectedGlobalId,
  onSelectGlobalId,
  grids,
  coordMatrix,
  showStructuralGrid,
  translucentSlabs,
  resetCounter,
}: IfcSceneProps) {
  const [hoveredKey, setHoveredKey] = useState<string | null>(null);

  useEffect(() => {
    document.body.style.cursor = hoveredKey ? "pointer" : "auto";
    return () => {
      document.body.style.cursor = "auto";
    };
  }, [hoveredKey]);

  const handlePointerClick = (event: ThreeEvent<MouseEvent>, globalId: string | null) => {
    event.stopPropagation();
    onSelectGlobalId?.(globalId);
  };

  return (
    <>
      <color attach="background" args={["#020617"]} />
      <ambientLight intensity={0.65} />
      <directionalLight position={[25, 45, 30]} intensity={1.15} />
      <directionalLight position={[-25, 20, -25]} intensity={0.45} color="#bae6fd" />
      <Grid
        position={[0, -0.02, 0]}
        args={[120, 120]}
        cellSize={1}
        sectionSize={5}
        cellColor="#1e293b"
        sectionColor="#334155"
        fadeDistance={140}
        infiniteGrid
      />
      <group rotation={[-Math.PI / 2, 0, 0]} onPointerMissed={() => onSelectGlobalId?.(null)}>
        {showStructuralGrid && <StructuralGridLines grids={grids} coordMatrix={coordMatrix} />}
        {visibleMeshes.map((mesh) => {
          const isSelected = Boolean(selectedGlobalId && mesh.globalId === selectedGlobalId);
          const isHovered = hoveredKey === mesh.key;
          const isSlab = mesh.ifcClass.toUpperCase() === "IFCSLAB";
          const color = isSelected ? "#38bdf8" : isHovered ? "#7dd3fc" : mesh.color;
          const emissive = isSelected ? "#0284c7" : isHovered ? "#0c4a6e" : "#000000";
          const emissiveIntensity = isSelected ? 0.55 : isHovered ? 0.25 : 0;
          const effectiveOpacity = isSlab && translucentSlabs && !isSelected ? 0.35 : mesh.opacity;

          return (
            <mesh
              key={mesh.key}
              geometry={mesh.geometry}
              onClick={(e) => handlePointerClick(e, mesh.globalId)}
              onPointerOver={(e) => {
                e.stopPropagation();
                setHoveredKey(mesh.key);
              }}
              onPointerOut={(e) => {
                e.stopPropagation();
                setHoveredKey((prev) => (prev === mesh.key ? null : prev));
              }}
            >
              <meshStandardMaterial
                color={color}
                emissive={emissive}
                emissiveIntensity={emissiveIntensity}
                roughness={isSelected ? 0.35 : 0.68}
                metalness={0.08}
                transparent={effectiveOpacity < 1}
                opacity={effectiveOpacity}
                depthWrite={effectiveOpacity >= 0.99}
                side={THREE.DoubleSide}
              />
            </mesh>
          );
        })}
      </group>
      <CameraAutoFit meshes={allMeshes} resetCounter={resetCounter} />
    </>
  );
}

export function IfcCanvas({
  ifcBuffer,
  selectedGlobalId,
  onSelectGlobalId,
  elements = [],
  grids = [],
  wasmPath = DEFAULT_WASM_PATH,
}: IfcCanvasProps) {
  const [meshes, setMeshes] = useState<ExtractedMesh[]>([]);
  const [coordMatrix, setCoordMatrix] = useState<number[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [resetCounter, setResetCounter] = useState(0);

  const [controlsOpen, setControlsOpen] = useState(false);
  const [hiddenClasses, setHiddenClasses] = useState<Set<string>>(() => new Set());
  const [hiddenStoreys, setHiddenStoreys] = useState<Set<string>>(() => new Set());
  const [showStructuralGrid, setShowStructuralGrid] = useState(true);
  const [translucentSlabs, setTranslucentSlabs] = useState(false);

  const gidToStorey = useMemo(() => {
    const map = new Map<string, string>();
    for (const el of elements) {
      if (el.ifc_global_id && el.storey_name) {
        map.set(el.ifc_global_id, el.storey_name);
      }
    }
    return map;
  }, [elements]);

  const availableClasses = useMemo(() => {
    const counts = new Map<string, number>();
    for (const mesh of meshes) {
      const key = mesh.ifcClass.toUpperCase();
      counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return Array.from(counts.entries()).sort((a, b) => a[0].localeCompare(b[0]));
  }, [meshes]);

  const availableStoreys = useMemo(() => {
    const set = new Set<string>();
    for (const mesh of meshes) {
      const storey = mesh.globalId ? gidToStorey.get(mesh.globalId) : undefined;
      if (storey) set.add(storey);
    }
    return Array.from(set).sort();
  }, [meshes, gidToStorey]);

  const visibleMeshes = useMemo(() => {
    return meshes.filter((mesh) => {
      if (hiddenClasses.has(mesh.ifcClass.toUpperCase())) return false;
      const storey = mesh.globalId ? gidToStorey.get(mesh.globalId) : undefined;
      if (storey && hiddenStoreys.has(storey)) return false;
      return true;
    });
  }, [meshes, hiddenClasses, hiddenStoreys, gidToStorey]);

  const toggleClass = (classKey: string) => {
    setHiddenClasses((prev) => {
      const next = new Set(prev);
      if (next.has(classKey)) next.delete(classKey);
      else next.add(classKey);
      return next;
    });
  };

  const toggleStorey = (storey: string) => {
    setHiddenStoreys((prev) => {
      const next = new Set(prev);
      if (next.has(storey)) next.delete(storey);
      else next.add(storey);
      return next;
    });
  };

  const showAll = () => {
    setHiddenClasses(new Set());
    setHiddenStoreys(new Set());
    setShowStructuralGrid(true);
    setTranslucentSlabs(false);
  };

  useEffect(() => {
    let cancelled = false;
    const createdGeometries: THREE.BufferGeometry[] = [];

    if (!ifcBuffer) {
      setMeshes([]);
      setError(null);
      setLoading(false);
      return;
    }

    async function parseIfc(buffer: ArrayBuffer) {
      setLoading(true);
      setError(null);
      let api: import("web-ifc").IfcAPI | null = null;
      let modelID: number | null = null;

      try {
        const WebIFC = await import("web-ifc");
        api = new WebIFC.IfcAPI();
        api.SetWasmPath(wasmPath, true);
        await api.Init(undefined, true);

        if (cancelled) return;

        const data = new Uint8Array(buffer);
        modelID = api.OpenModel(data, { COORDINATE_TO_ORIGIN: true });
        let capturedCoord: number[] | null = null;
        try {
          const cm = api.GetCoordinationMatrix(modelID);
          if (Array.isArray(cm) && cm.length === 16) {
            capturedCoord = cm;
          }
        } catch {
          capturedCoord = null;
        }

        const extracted: ExtractedMesh[] = [];
        const lineCache = new Map<number, { globalId: string | null; ifcClass: string }>();

        const resolveMeta = (expressID: number) => {
          const cached = lineCache.get(expressID);
          if (cached) return cached;
          let globalId: string | null = null;
          let ifcClass = "IfcElement";
          try {
            const line = api?.GetLine(modelID as number, expressID) as
              | { GlobalId?: { value?: string }; type?: number }
              | undefined;
            if (line?.GlobalId?.value) {
              globalId = String(line.GlobalId.value);
            }
            if (typeof line?.type === "number" && api) {
              const name = api.GetNameFromTypeCode(line.type);
              if (name) ifcClass = name;
            }
          } catch {
            // Leave fallback metadata if a single product line fails to resolve.
          }
          const meta = { globalId, ifcClass };
          lineCache.set(expressID, meta);
          return meta;
        };

        api.StreamAllMeshes(modelID, (flatMesh) => {
          try {
            const meta = resolveMeta(flatMesh.expressID);
            const size = flatMesh.geometries.size();
            for (let i = 0; i < size; i += 1) {
              const placed = flatMesh.geometries.get(i);
              if (placed.geomType !== 0) continue;
              const geom = api!.GetGeometry(modelID as number, placed.geometryExpressID);
              try {
                const verts = api!.GetVertexArray(geom.GetVertexData(), geom.GetVertexDataSize());
                const indices = api!.GetIndexArray(geom.GetIndexData(), geom.GetIndexDataSize());
                const threeGeom = buildBufferGeometry(verts, indices, placed.flatTransformation);
                if (!threeGeom) continue;

                createdGeometries.push(threeGeom);
                const { color, opacity } = resolveColor(
                  meta.ifcClass,
                  placed.color.x,
                  placed.color.y,
                  placed.color.z,
                  placed.color.w,
                  placed.hasColor,
                );
                extracted.push({
                  key: `${flatMesh.expressID}-${placed.geometryExpressID}-${i}`,
                  expressId: flatMesh.expressID,
                  globalId: meta.globalId,
                  ifcClass: meta.ifcClass,
                  geometry: threeGeom,
                  color,
                  opacity,
                });
              } finally {
                if (typeof (geom as { delete?: () => void }).delete === "function") {
                  (geom as { delete: () => void }).delete();
                }
              }
            }
          } finally {
            if (typeof (flatMesh as { delete?: () => void }).delete === "function") {
              (flatMesh as { delete: () => void }).delete();
            }
          }
        });

        if (cancelled) {
          createdGeometries.forEach((g) => g.dispose());
          return;
        }

        setCoordMatrix(capturedCoord);
        setMeshes(extracted);
      } catch (err) {
        createdGeometries.forEach((g) => g.dispose());
        if (!cancelled) {
          const message = err instanceof Error ? err.message : "Failed to initialize web-ifc WASM viewer.";
          setMeshes([]);
          setError(
            `${message} (WASM path: ${wasmPath}). Ensure web-ifc.wasm is reachable or pass a local wasmPath.`,
          );
        }
      } finally {
        if (api && modelID !== null) {
          try {
            api.CloseModel(modelID);
          } catch {
            // Model may already be closed during teardown.
          }
        }
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    void parseIfc(ifcBuffer);

    return () => {
      cancelled = true;
      createdGeometries.forEach((g) => g.dispose());
    };
  }, [ifcBuffer, wasmPath, reloadNonce]);

  if (!ifcBuffer) {
    return (
      <div className="flex h-full min-h-[380px] flex-col items-center justify-center gap-2.5 rounded-xl border border-dashed border-slate-700 bg-slate-950/60 p-8 text-center">
        <Box className="h-9 w-9 text-slate-600" />
        <p className="text-sm font-medium text-slate-300">No IFC model loaded for this revision</p>
        <p className="max-w-sm text-xs text-slate-500">
          Upload an `.ifc` file or generate a conceptual RC commercial building IFC4 model to inspect it in 3D.
        </p>
      </div>
    );
  }

  if (error) {
    return (
      <div
        role="alert"
        className="flex h-full min-h-[380px] flex-col items-center justify-center gap-3 rounded-xl border border-amber-500/40 bg-amber-950/20 p-6 text-center"
      >
        <AlertTriangle className="h-8 w-8 text-amber-400" />
        <div className="space-y-1">
          <h3 className="text-sm font-semibold text-amber-200">web-ifc 3D Engine Could Not Load</h3>
          <p className="max-w-md text-xs text-amber-100/80">{error}</p>
        </div>
        <button
          type="button"
          onClick={() => setReloadNonce((n) => n + 1)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-950/60 px-3 py-1.5 text-xs text-amber-200 hover:bg-amber-900/60"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Retry Loading IFC
        </button>
      </div>
    );
  }

  return (
    <div className="relative h-full min-h-[420px] w-full overflow-hidden rounded-xl border border-slate-800 bg-slate-950">
      <CanvasErrorBoundary>
        <Canvas
          camera={{ position: [20, 16, 20], fov: 45 }}
          onCreated={({ gl }) => {
            gl.domElement.addEventListener("webglcontextlost", (e) => {
              e.preventDefault();
              setError("WebGL rendering context was lost.");
            });
          }}
        >
          <IfcScene
            allMeshes={meshes}
            visibleMeshes={visibleMeshes}
            selectedGlobalId={selectedGlobalId}
            onSelectGlobalId={onSelectGlobalId}
            grids={grids}
            coordMatrix={coordMatrix}
            showStructuralGrid={showStructuralGrid}
            translucentSlabs={translucentSlabs}
            resetCounter={resetCounter}
          />
        </Canvas>
      </CanvasErrorBoundary>

      {/* Top-right Visibility Controls toolbar */}
      <div className="absolute right-3 top-3 flex flex-col items-end gap-2">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setResetCounter((c) => c + 1)}
            title="Reset Camera View"
            aria-label="Reset camera view"
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700/90 bg-slate-950/85 px-2.5 py-1.5 text-[11px] font-medium text-slate-200 hover:bg-slate-900"
          >
            <RotateCcw className="h-3 w-3" /> Reset View
          </button>
          <button
            type="button"
            onClick={() => setControlsOpen((o) => !o)}
            aria-expanded={controlsOpen}
            aria-label="Toggle visibility controls"
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-[11px] font-medium transition ${
              controlsOpen
                ? "border-sky-500/70 bg-sky-950/85 text-sky-200"
                : "border-slate-700/90 bg-slate-950/85 text-slate-200 hover:bg-slate-900"
            }`}
          >
            <Layers className="h-3 w-3" /> Visibility
          </button>
        </div>

        {controlsOpen && (
          <div
            role="region"
            aria-label="Visibility controls"
            className="w-56 space-y-3 rounded-xl border border-slate-700/90 bg-slate-950/95 p-3 text-[11px] text-slate-200 shadow-xl backdrop-blur-sm"
          >
            <div className="flex items-center justify-between">
              <span className="font-semibold uppercase tracking-wider text-slate-400">Categories</span>
              <button
                type="button"
                onClick={showAll}
                className="text-[10px] font-medium text-sky-400 hover:text-sky-300"
              >
                Show All
              </button>
            </div>
            <div className="space-y-1">
              {availableClasses.map(([classKey, count]) => {
                const hidden = hiddenClasses.has(classKey);
                return (
                  <button
                    key={classKey}
                    type="button"
                    onClick={() => toggleClass(classKey)}
                    className={`flex w-full items-center justify-between rounded-md border px-2 py-1 text-left transition ${
                      hidden
                        ? "border-slate-800 bg-slate-900/40 text-slate-500"
                        : "border-slate-700/70 bg-slate-900/80 text-slate-200 hover:bg-slate-800"
                    }`}
                  >
                    <span className="inline-flex items-center gap-1.5">
                      {hidden ? <EyeOff className="h-3 w-3" /> : <Eye className="h-3 w-3 text-sky-400" />}
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: CATEGORY_COLORS[classKey] ?? "#94a3b8", opacity: hidden ? 0.35 : 1 }}
                      />
                      {friendlyClassLabel(classKey)}
                    </span>
                    <span className="font-mono text-[10px] text-slate-400">{count}</span>
                  </button>
                );
              })}
            </div>

            {availableStoreys.length > 0 && (
              <div className="space-y-1 border-t border-slate-800 pt-2">
                <span className="block font-semibold uppercase tracking-wider text-slate-400">Storeys</span>
                <div className="flex flex-wrap gap-1">
                  {availableStoreys.map((storey) => {
                    const hidden = hiddenStoreys.has(storey);
                    return (
                      <button
                        key={storey}
                        type="button"
                        onClick={() => toggleStorey(storey)}
                        className={`rounded border px-2 py-0.5 text-[10px] font-medium transition ${
                          hidden
                            ? "border-slate-800 bg-slate-900/30 text-slate-500 line-through"
                            : "border-sky-500/40 bg-sky-950/50 text-sky-200 hover:bg-sky-900/60"
                        }`}
                      >
                        {storey}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            <div className="space-y-1.5 border-t border-slate-800 pt-2">
              <label className="flex cursor-pointer items-center justify-between gap-2 text-slate-300">
                <span>See-through Slabs</span>
                <input
                  type="checkbox"
                  checked={translucentSlabs}
                  onChange={(e) => setTranslucentSlabs(e.target.checked)}
                  className="rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-500"
                />
              </label>
              {grids.length > 0 && (
                <label className="flex cursor-pointer items-center justify-between gap-2 text-slate-300">
                  <span>Structural Grid (IfcGrid)</span>
                  <input
                    type="checkbox"
                    checked={showStructuralGrid}
                    onChange={(e) => setShowStructuralGrid(e.target.checked)}
                    className="rounded border-slate-600 bg-slate-900 text-sky-500 focus:ring-sky-500"
                  />
                </label>
              )}
            </div>
          </div>
        )}
      </div>

      {loading && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-slate-950/80 backdrop-blur-xs">
          <Loader2 className="h-6 w-6 animate-spin text-sky-400" />
          <span className="text-xs text-slate-300">Parsing IFC4 geometry with web-ifc…</span>
        </div>
      )}

      {!loading && meshes.length === 0 && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center p-6 text-center">
          <p className="rounded-lg border border-slate-800 bg-slate-900/90 px-4 py-2 text-xs text-slate-400">
            IFC file loaded, but no triangle solid meshes were emitted.
          </p>
        </div>
      )}

      <div className="pointer-events-none absolute bottom-3 left-3 flex flex-wrap items-center gap-2 rounded-lg border border-slate-800/80 bg-slate-950/80 px-2.5 py-1.5 text-[11px] text-slate-300">
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-sky-400" /> Column
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-amber-400" /> Beam
        </span>
        <span className="inline-flex items-center gap-1">
          <span className="h-2 w-2 rounded-full bg-slate-400" /> Slab
        </span>
        <span className="text-slate-500">
          · {visibleMeshes.length}/{meshes.length} meshes · Drag: rotate · Scroll: zoom · Right-drag: pan
        </span>
      </div>
    </div>
  );
}
