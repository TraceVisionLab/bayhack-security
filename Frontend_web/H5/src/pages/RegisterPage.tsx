import { FormEvent, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { AuthShell, authDelay } from "../components/AuthShell";
import { signIn } from "../session";

export default function RegisterPage() {
  const navigate = useNavigate();
  const [phone, setPhone] = useState("15521048023");
  const [code, setCode] = useState("1234");
  const [password, setPassword] = useState("123456789");
  const [revealed, setRevealed] = useState(false);
  const [seconds, setSeconds] = useState(0);

  useEffect(() => {
    if (seconds <= 0) return;
    const timer = window.setTimeout(() => setSeconds(seconds - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [seconds]);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    signIn(phone);
    navigate("/", { replace: true });
  };

  return (
    <AuthShell mode="register" title="创建账号" subtitle="加入 TraceScope Vision">
      <form className="auth-form" onSubmit={submit}>
        <div className="auth-card auth-rise" style={authDelay(180)}>
          <div className="auth-field">
            <input
              id="register-phone"
              className="auth-field__input"
              placeholder=" "
              inputMode="tel"
              autoComplete="tel"
              value={phone}
              onChange={(event) => setPhone(event.target.value)}
            />
            <label className="auth-field__label" htmlFor="register-phone">手机号码</label>
          </div>
          <div className="auth-field auth-field--action">
            <input
              id="register-code"
              className="auth-field__input"
              placeholder=" "
              inputMode="numeric"
              value={code}
              onChange={(event) => setCode(event.target.value)}
            />
            <label className="auth-field__label" htmlFor="register-code">验证码</label>
            <button
              type="button"
              className="auth-field__action"
              disabled={seconds > 0}
              onClick={() => setSeconds(60)}
            >
              {seconds > 0 ? `${seconds}s` : "获取验证码"}
            </button>
          </div>
          <div className="auth-field auth-field--action">
            <input
              id="register-password"
              className="auth-field__input"
              placeholder=" "
              type={revealed ? "text" : "password"}
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            <label className="auth-field__label" htmlFor="register-password">密码</label>
            <button
              type="button"
              className="auth-field__action"
              onClick={() => setRevealed((value) => !value)}
            >
              {revealed ? "隐藏" : "显示"}
            </button>
          </div>
        </div>

        <button type="submit" className="auth-submit auth-rise" style={authDelay(260)}>注册</button>
      </form>
    </AuthShell>
  );
}
