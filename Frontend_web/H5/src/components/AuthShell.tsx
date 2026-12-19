import { CSSProperties, ReactNode, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { ChevronLeft } from "lucide-react";
import { BRAND_SLOGAN, BrandMark } from "./BrandMark";

export const authDelay = (value: number) => ({ "--d": `${value}ms` }) as CSSProperties;

export function AuthShell(props: {
  mode: "login" | "register";
  title: string;
  subtitle: string;
  children: ReactNode;
}) {
  const { mode, title, subtitle, children } = props;
  const navigate = useNavigate();
  const [settled, setSettled] = useState(false);

  useEffect(() => setSettled(true), []);

  return (
    <div className="page page--auth">
      <div className="ambient" aria-hidden />
      <div className="auth-glow auth-glow--a" aria-hidden />
      <div className="auth-glow auth-glow--b" aria-hidden />

      <header className="auth-top">
        <button type="button" className="auth-back" onClick={() => navigate(-1)} aria-label="返回">
          <ChevronLeft size={20} />
        </button>
        <nav className={`auth-seg${settled && mode === "register" ? " auth-seg--register" : ""}`}>
          <span className="auth-seg__thumb" aria-hidden />
          <button
            type="button"
            aria-current={mode === "login" ? "page" : undefined}
            onClick={() => mode !== "login" && navigate("/login")}
          >
            登录
          </button>
          <button
            type="button"
            aria-current={mode === "register" ? "page" : undefined}
            onClick={() => mode !== "register" && navigate("/register")}
          >
            注册
          </button>
        </nav>
      </header>

      <main className="auth-content">
        <div className="auth-brand auth-rise" style={authDelay(0)}>
          <span className="auth-brand__halo" aria-hidden />
          <span className="auth-brand__ring" aria-hidden />
          <span className="auth-brand__ring auth-brand__ring--outer" aria-hidden />
          <span className="auth-brand__tile">
            <BrandMark size={46} />
            <span className="auth-brand__scan" aria-hidden />
          </span>
        </div>
        <h1 className="auth-title auth-rise" style={authDelay(70)}>{title}</h1>
        <p className="auth-sub auth-rise" style={authDelay(120)}>{subtitle}</p>
        {children}
      </main>

      <footer className="auth-foot auth-rise" style={authDelay(360)}>
        <span className="auth-foot__line" aria-hidden />
        <span>{BRAND_SLOGAN}</span>
      </footer>
    </div>
  );
}
