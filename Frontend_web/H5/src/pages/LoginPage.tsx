import { FormEvent, useState } from "react";
import { useNavigate } from "react-router";
import { AuthShell, authDelay } from "../components/AuthShell";
import { signIn } from "../session";

export default function LoginPage() {
  const navigate = useNavigate();
  const [phone, setPhone] = useState("15521048023");
  const [password, setPassword] = useState("123456789");
  const [revealed, setRevealed] = useState(false);

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    signIn(phone);
    navigate("/", { replace: true });
  };

  return (
    <AuthShell mode="login" title="欢迎回来" subtitle="登录 TraceScope Vision">
      <form className="auth-form" onSubmit={submit}>
        <div className="auth-card auth-rise" style={authDelay(180)}>
          <div className="auth-field">
            <input
              id="login-phone"
              className="auth-field__input"
              placeholder=" "
              inputMode="tel"
              autoComplete="tel"
              value={phone}
              onChange={(event) => setPhone(event.target.value)}
            />
            <label className="auth-field__label" htmlFor="login-phone">手机号码</label>
          </div>
          <div className="auth-field auth-field--action">
            <input
              id="login-password"
              className="auth-field__input"
              placeholder=" "
              type={revealed ? "text" : "password"}
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
            <label className="auth-field__label" htmlFor="login-password">密码</label>
            <button
              type="button"
              className="auth-field__action"
              onClick={() => setRevealed((value) => !value)}
            >
              {revealed ? "隐藏" : "显示"}
            </button>
          </div>
        </div>

        <button type="submit" className="auth-submit auth-rise" style={authDelay(260)}>登录</button>
      </form>
    </AuthShell>
  );
}
