import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { getServiceConfig, getUser, listCameras, listGroups, listRecordings, subscribeServiceConfig } from "./api/client";
import type { Camera, DeviceGroup, Recording, User } from "./api/types";
import { useLoad } from "./hooks";

export interface StationData {
  groups: DeviceGroup[];
  cameras: Camera[];
  recordings: Recording[];
  /** camera_id → its recordings, newest first */
  recordingsByCamera: Map<string, Recording[]>;
}

interface StationContextValue {
  user: { data: User | null; error: unknown; loading: boolean; reload: () => void };
  station: {
    data: StationData | null; error: unknown; loading: boolean; reload: () => void;
  };
  mode: "mock" | "real";
}

const StationContext = createContext<StationContextValue | null>(null);

export function StationProvider(props: { children: ReactNode }) {
  const [mode, setMode] = useState(() => getServiceConfig().mode);
  useEffect(() => subscribeServiceConfig(() => setMode(getServiceConfig().mode)), []);

  const user = useLoad<User>((signal) => getUser(signal), [mode]);
  const station = useLoad<StationData>(async (signal) => {
    const [groups, cameras, recordings] = await Promise.all([
      listGroups(signal), listCameras(signal), listRecordings(signal),
    ]);
    const published = recordings.filter((r) => r.publication_status === "published");
    const recordingsByCamera = new Map<string, Recording[]>();
    for (const rec of published) {
      recordingsByCamera.set(rec.camera_id, [...(recordingsByCamera.get(rec.camera_id) ?? []), rec]);
    }
    return { groups, cameras, recordings: published, recordingsByCamera };
  }, [mode]);

  const value = useMemo<StationContextValue>(
    () => ({ user, station, mode }),
    [user, station, mode],
  );
  return <StationContext.Provider value={value}>{props.children}</StationContext.Provider>;
}

export function useStation(): StationContextValue {
  const ctx = useContext(StationContext);
  if (!ctx) throw new Error("useStation must be used inside StationProvider");
  return ctx;
}

export function cameraName(data: StationData | null | undefined, cameraId: string): string {
  return data?.cameras.find((c) => c.camera_id === cameraId)?.name ?? cameraId;
}

export function groupName(data: StationData | null | undefined, groupId: string): string {
  return data?.groups.find((g) => g.group_id === groupId)?.name ?? groupId;
}
