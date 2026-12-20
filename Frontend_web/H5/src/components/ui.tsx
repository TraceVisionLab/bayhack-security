import type { ReactNode } from "react";
import { useEffect, useLayoutEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { ArrowUp, CalendarClock, ChevronLeft, Home, ScanSearch, Settings2, TriangleAlert, X } from "lucide-react";
import { errorMessage } from "../format";
import { useReveal } from "../hooks";

export function IconButton(props: {
  label: string; children: ReactNode; onClick?: () => void; disabled?: boolean; className?: string;
}) {
  return (
    <button type="button" aria-label={props.label} title={props.label}
      className={"icon-btn" + (props.className ? ` ${props.className}` : "")}
      onClick={props.onClick} disabled={props.disabled}>
      {props.children}
    </button>
  );
}

export function SubHeader(props: { title: string; back?: string; right?: ReactNode }) {
  const navigate = useNavigate();
  return (
    <header className="sub-header">
      <IconButton label="返回" onClick={() => (props.back ? navigate(props.back) : navigate(-1))}>
        <ChevronLeft size={24} />
      </IconButton>
      <h1>{props.title}</h1>
      <div className="sub-header__right">{props.right}</div>
    </header>
  );
}

export type TagTone = "blue" | "green" | "amber" | "red" | "gray" | "neutral" | "silver";

export function Tag(props: { tone?: TagTone; children: ReactNode }) {
  return <span className={"tag tag--" + (props.tone ?? "neutral")}>{props.children}</span>;
}

export function Spinner(props: { label?: string }) {
  return (
    <div className="state-block" role="status">
      <span className="spinner" aria-hidden />
      <p>{props.label ?? "正在加载…"}</p>
    </div>
  );
}

/** Shimmer placeholder used while data is loading; multi-line via `lines`. */
export function Skeleton(props: { width?: number | string; height?: number; radius?: number; lines?: number; className?: string }) {
  const cls = "trace-skeleton" + (props.className ? ` ${props.className}` : "");
  const lines = props.lines ?? 0;
  if (lines > 1) {
    return (
      <span className={cls + " trace-skeleton--lines"} aria-hidden>
        {Array.from({ length: lines }, (_, i) => (
          <i key={i} style={{ height: props.height ?? 12, width: i === lines - 1 ? "62%" : "100%" }} />
        ))}
      </span>
    );
  }
  return (
    <span
      className={cls}
      aria-hidden
      style={{ width: props.width ?? "100%", height: props.height ?? 12, borderRadius: props.radius ?? 6 }}
    />
  );
}

export function Reveal(props: { children: ReactNode; className?: string; delay?: number }) {
  const { ref, visible } = useReveal();
  return (
    <div
      ref={ref}
      className={`reveal${visible ? " is-visible" : ""}${props.className ? ` ${props.className}` : ""}`}
      style={props.delay ? { "--reveal-delay": `${props.delay}ms` } as React.CSSProperties : undefined}
    >
      {props.children}
    </div>
  );
}

export function ScrollToTop() {
  const [visible, setVisible] = useState(false);
  const [composerH, setComposerH] = useState(0);
  const { pathname } = useLocation();
  useLayoutEffect(() => {
    window.scrollTo({ top: 0, behavior: "instant" });
  }, [pathname]);
  useEffect(() => {
    const container = document.querySelector<HTMLElement>(".trace__body");
    const getScrollTop = () => container ? container.scrollTop : window.scrollY;
    const update = () => setVisible(getScrollTop() > 420);
    update();
    const target = container ?? window;
    target.addEventListener("scroll", update, { passive: true });
    const composer = document.querySelector<HTMLElement>(".composer");
    setComposerH(composer?.offsetHeight ?? 0);
    const observer = composer ? new ResizeObserver(() => setComposerH(composer.offsetHeight)) : null;
    if (composer) observer?.observe(composer);
    return () => { target.removeEventListener("scroll", update); observer?.disconnect(); };
  }, [pathname]);
  const toTop = () => {
    const container = document.querySelector<HTMLElement>(".trace__body");
    if (container) container.scrollTo({ top: 0, behavior: "smooth" });
    else window.scrollTo({ top: 0, behavior: "smooth" });
  };
  return (
    <button
      type="button"
      className={`scroll-top${visible ? " is-visible" : ""}`}
      style={composerH ? { bottom: composerH + 12 } : undefined}
      aria-label="返回顶部"
      onClick={toTop}
      tabIndex={visible ? 0 : -1}
    >
      <ArrowUp size={19} aria-hidden />
    </button>
  );
}

export function EmptyState(props: { title: string; detail?: string }) {
  return (
    <div className="state-block">
      <ScanSearch size={30} className="state-block__icon" aria-hidden />
      <p className="state-block__title">{props.title}</p>
      {props.detail && <p className="state-block__detail">{props.detail}</p>}
    </div>
  );
}

export function ErrorState(props: { error: unknown; title?: string; onRetry?: () => void }) {
  return (
    <div className="state-block" role="alert">
      <TriangleAlert size={30} className="state-block__icon state-block__icon--red" aria-hidden />
      <p className="state-block__title">{props.title ?? "暂时无法读取数据"}</p>
      <p className="state-block__detail">{errorMessage(props.error)}</p>
      {props.onRetry && (
        <button type="button" className="btn btn--ghost" onClick={props.onRetry}>重试</button>
      )}
    </div>
  );
}

export function Sheet(props: {
  title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; tall?: boolean;
}) {
  return (
    <div className="sheet-root" role="dialog" aria-modal="true" aria-label={props.title}>
      <button type="button" className="sheet-backdrop" aria-label="关闭" onClick={props.onClose} />
      <section className={"sheet" + (props.tall ? " sheet--tall" : "")}>
        <div className="sheet__grab" aria-hidden />
        <header className="sheet__head">
          <h2>{props.title}</h2>
          <IconButton label="关闭" onClick={props.onClose}><X size={20} /></IconButton>
        </header>
        <div className="sheet__body">{props.children}</div>
        {props.footer && <footer className="sheet__foot">{props.footer}</footer>}
      </section>
    </div>
  );
}

const NAV_ITEMS = [
  { to: "/", label: "首页", icon: Home },
  { to: "/events", label: "事件", icon: CalendarClock },
  { to: "/trace", label: "追溯", icon: ScanSearch },
  { to: "/profile", label: "我的", icon: Settings2 },
] as const;

export function BottomNav() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  const active = (to: string) => to === "/" ? pathname === "/" : pathname.startsWith(to);
  return (
    <nav className="bottom-nav" aria-label="主导航">
      {NAV_ITEMS.map((item) => {
        const Icon = item.icon;
        const isActive = active(item.to);
        return (
          <button key={item.to} type="button" aria-current={isActive ? "page" : undefined}
            className={"bottom-nav__item" + (isActive ? " is-active" : "")}
            onClick={() => navigate(item.to)}>
            <span className="bottom-nav__icon" aria-hidden>
              <Icon size={22} strokeWidth={isActive ? 2.4 : 2} />
            </span>
            <span className="bottom-nav__label">{item.label}</span>
            <span className="bottom-nav__mark" aria-hidden />
          </button>
        );
      })}
    </nav>
  );
}

export function StatusPill(props: { online: "online" | "offline" | "unknown" }) {
  const label = props.online === "online" ? "在线" : props.online === "offline" ? "离线" : "状态未知";
  return (
    <span className={"status-pill status-pill--" + props.online}>
      <span className="status-pill__dot" aria-hidden />
      {label}
    </span>
  );
}
