import { useSyncExternalStore } from "react";

export interface Session {
  phone: string;
}

const STORAGE_KEY = "bayhack.session";
const listeners = new Set<() => void>();

let current: Session | null = readStore();

function readStore(): Session | null {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<Session>;
    return typeof value.phone === "string" && value.phone ? { phone: value.phone } : null;
  } catch {
    return null;
  }
}

export function getSession(): Session | null {
  return current;
}

export function subscribeSession(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function commit(next: Session | null) {
  current = next;
  try {
    if (next) window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch { /* storage unavailable: session stays in memory */ }
  listeners.forEach((listener) => listener());
}

export function signIn(phone: string) {
  commit({ phone: phone.trim() });
}

export function signOut() {
  commit(null);
}

export function useSession(): Session | null {
  return useSyncExternalStore(subscribeSession, getSession);
}
