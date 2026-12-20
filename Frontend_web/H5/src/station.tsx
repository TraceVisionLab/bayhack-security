import { createContext, useContext, useMemo, type ReactNode } from "react";
import type { MonitorAction } from "./api/monitor";
import { useSession, type Session } from "./session";

export type CameraRole = "door" | "shelf";

export interface StationCamera {
  key: CameraRole;
  name: string;
  description: string;
  actions: MonitorAction[];
}

/** The station has exactly two fixed camera positions; events join by action. */
export const STATION_CAMERAS: StationCamera[] = [
  { key: "door", name: "门口", description: "进出通道", actions: ["in", "out"] },
  { key: "shelf", name: "货架", description: "货架交互区", actions: ["interaction"] },
];

export function isCameraRole(value: string | null | undefined): value is CameraRole {
  return value === "door" || value === "shelf";
}

export function roleOfAction(action: string): CameraRole {
  return action === "interaction" ? "shelf" : "door";
}

export function cameraDef(role: CameraRole): StationCamera {
  return STATION_CAMERAS.find((c) => c.key === role) as StationCamera;
}

/** Display name for an original edge camera_id; unknown ids show as-is. */
export function cameraName(
  cameras: ReadonlyArray<{ camera_id: string; name: string }> | null | undefined,
  cameraId: string | null | undefined,
): string {
  if (!cameraId) return "未知机位";
  return cameras?.find((c) => c.camera_id === cameraId)?.name ?? cameraId;
}

interface StationContextValue {
  session: Session | null;
}

const StationContext = createContext<StationContextValue | null>(null);

export function StationProvider(props: { children: ReactNode }) {
  const session = useSession();
  const value = useMemo<StationContextValue>(() => ({ session }), [session]);
  return <StationContext.Provider value={value}>{props.children}</StationContext.Provider>;
}

export function useStation(): StationContextValue {
  const ctx = useContext(StationContext);
  if (!ctx) throw new Error("useStation must be used inside StationProvider");
  return ctx;
}
