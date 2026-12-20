import { useCallback, useEffect, useRef, useState } from "react";
import { isAbort } from "./format";
import { EventFeed, type FeedFilter, type MonitorEvent } from "./api/monitor";

/** Async loader with abort + reload, mirroring pages' data needs. */
export function useLoad<T>(
  loader: ((signal: AbortSignal) => Promise<T>) | null,
  deps: unknown[],
): { data: T | null; error: unknown; loading: boolean; reload: () => void } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(Boolean(loader));
  const [nonce, setNonce] = useState(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  useEffect(() => {
    const active = loaderRef.current;
    if (!active) {
      setData(null);
      setLoading(false);
      return undefined;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    active(controller.signal).then(
      (value) => {
        if (!controller.signal.aborted) {
          setData(value);
          setLoading(false);
        }
      },
      (err: unknown) => {
        if (!controller.signal.aborted && !isAbort(err)) {
          setError(err);
          setLoading(false);
        }
      },
    );
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { data, error, loading, reload };
}

/** Local preference persisted to localStorage, with a typed default. */
export function useLocalPreference<T>(key: string, initial: T): [T, (v: T | ((prev: T) => T)) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const raw = window.localStorage.getItem(key);
      return raw ? (JSON.parse(raw) as T) : initial;
    } catch {
      return initial;
    }
  });
  const set = useCallback((next: T | ((prev: T) => T)) => {
    setValue((prev) => {
      const resolved = typeof next === "function" ? (next as (p: T) => T)(prev) : next;
      try { window.localStorage.setItem(key, JSON.stringify(resolved)); } catch { /* noop */ }
      return resolved;
    });
  }, [key]);
  return [value, set];
}

/**
 * Pointer-tracked 3D tilt for cards: returns handlers to spread on an element
 * and sets CSS variables --rx/--ry consumed by .tilt / .tilt__shine.
 */
export function useTilt<T extends HTMLElement>(maxDeg = 7) {
  const ref = useRef<T | null>(null);
  const onPointerMove = useCallback((event: React.PointerEvent<T>) => {
    if (event.pointerType !== "mouse") return;
    const el = event.currentTarget;
    const rect = el.getBoundingClientRect();
    const px = (event.clientX - rect.left) / rect.width - 0.5;
    const py = (event.clientY - rect.top) / rect.height - 0.5;
    el.style.setProperty("--rx", `${(-py * maxDeg).toFixed(2)}deg`);
    el.style.setProperty("--ry", `${(px * maxDeg).toFixed(2)}deg`);
    el.style.setProperty("--mx", `${((px + 0.5) * 100).toFixed(1)}%`);
    el.style.setProperty("--my", `${((py + 0.5) * 100).toFixed(1)}%`);
  }, [maxDeg]);
  const onPointerLeave = useCallback((event: React.PointerEvent<T>) => {
    const el = event.currentTarget;
    el.style.setProperty("--rx", "0deg");
    el.style.setProperty("--ry", "0deg");
  }, []);
  return { ref, onPointerMove, onPointerLeave };
}

/** Reveals content once it approaches the viewport; it stays visible afterwards. */
export function useReveal(rootMargin = "120px") {
  const ref = useRef<HTMLDivElement | null>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const element = ref.current;
    if (!element) return undefined;
    if (!("IntersectionObserver" in window)) {
      setVisible(true);
      return undefined;
    }
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        setVisible(true);
        observer.disconnect();
      }
    }, { rootMargin, threshold: 0 });
    observer.observe(element);
    return () => observer.disconnect();
  }, [rootMargin]);

  return { ref, visible };
}

/** Ticks every second; used for mute expiry and live clocks. */
export function useNow(intervalMs = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

/** Paged real-event feed with abort + stale-response isolation per filter. */
export function useEventFeed(filter: FeedFilter, pageSize = 20) {
  const [items, setItems] = useState<MonitorEvent[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(true);
  const [nonce, setNonce] = useState(0);
  const feedRef = useRef<EventFeed | null>(null);
  const busyRef = useRef(false);

  useEffect(() => {
    const feed = new EventFeed(filter, undefined, pageSize);
    feedRef.current = feed;
    const controller = new AbortController();
    let cancelled = false;
    setItems([]);
    setError(null);
    setLoading(true);
    setLoadingMore(false);
    setHasMore(true);
    busyRef.current = true;
    feed.loadMore(controller.signal).then(
      (page) => {
        if (cancelled || controller.signal.aborted) return;
        busyRef.current = false;
        setItems(page);
        setHasMore(feed.hasMore);
        setLoading(false);
      },
      (err: unknown) => {
        if (cancelled || controller.signal.aborted || isAbort(err)) return;
        busyRef.current = false;
        setError(err);
        setLoading(false);
      },
    );
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [filter, pageSize, nonce]);

  const loadMore = useCallback(() => {
    const feed = feedRef.current;
    if (!feed || busyRef.current || !feed.hasMore) return;
    const controller = new AbortController();
    busyRef.current = true;
    setLoadingMore(true);
    setError(null);
    feed.loadMore(controller.signal).then(
      (page) => {
        busyRef.current = false;
        setItems((prev) => [...prev, ...page]);
        setHasMore(feed.hasMore);
        setLoadingMore(false);
      },
      (err: unknown) => {
        busyRef.current = false;
        setLoadingMore(false);
        if (!controller.signal.aborted && !isAbort(err)) setError(err);
      },
    );
  }, []);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { items, error, loading, loadingMore, hasMore, loadMore, reload };
}
