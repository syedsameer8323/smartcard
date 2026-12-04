import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import Logo from "../../components/Logo.jsx";
import PasswordInput from "../../components/PasswordInput.jsx";
import RecaptchaV2 from "../../components/RecaptchaV2.jsx";
import Spinner from "../../components/Spinner.jsx";
import { DEVICE_KEY, useAuth } from "../../context/AuthContext.jsx";
import { ROLE_HOME } from "../../routes/ProtectedRoute.jsx";
import { parseApiError } from "../../services/api.js";
import "../../styles/rider.css";

/** Sign-in made for riders: big fields, "remember this phone" (no emailed code for 30 days), delivery accounts only. */
export default function DeliveryLogin() {
  const { login, verifyLoginOTP, resendLoginOTP, acceptSession } = useAuth();
  const navigate = useNavigate();
  const [step, setStep] = useState("password");
  const [form, setForm] = useState({ email: "", password: "" });
  const [remember, setRemember] = useState(true);
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [captcha, setCaptcha] = useState(null);
  const captchaRef = useRef(null);

  const finish = (user) => navigate(ROLE_HOME[user.role] || "/", { replace: true });

  const submitPassword = async (e) => {
    e.preventDefault();
    setError("");
    const token = captcha || captchaRef.current?.getToken?.();
    if (!token) return setError("Please complete the \"I'm not a robot\" check.");
    setBusy(true);
    try {
      const data = await login({ email: form.email.trim(), password: form.password, recaptcha_token: token, device_token: localStorage.getItem(DEVICE_KEY) || undefined });
      if (data.otp_required === false && data.access) return finish(acceptSession(data, true));
      setChallenge(data.challenge_id);
      setStep("code");
    } catch (err) {
      setError(parseApiError(err).message);
      captchaRef.current?.reset?.();
      setCaptcha(null);
    } finally { setBusy(false); }
  };

  const submitCode = async (e) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      finish(await verifyLoginOTP({ challenge_id: challenge, code, remember: true, remember_device: remember }));
    } catch (err) { setError(parseApiError(err).message); } finally { setBusy(false); }
  };

  const resend = async () => {
    try { await resendLoginOTP(challenge); setError(""); } catch (err) { setError(parseApiError(err).message); }
  };

  return (
    <div className="rd rd-auth">
      <div className="rd-card">
        <div className="top"><Logo /><span className="rd-chip">Rider</span></div>
        <h1>{step === "password" ? "Delivery partner sign in" : "Enter your code"}</h1>
        {step === "password" ? (
          <form onSubmit={submitPassword} noValidate>
            <label className="rd-label">Email<input className="rd-input" type="email" autoComplete="username" inputMode="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
            <PasswordInput id="dl-pw" label="Password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="current-password" />
            <label className="rd-check"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />Remember this phone for 30 days, so I don't need an emailed code each time</label>
            <RecaptchaV2 ref={captchaRef} onChange={setCaptcha} onError={setError} />
            {error && <p className="rd-err" role="alert">{error}</p>}
            <button className="rd-btn big block" disabled={busy || !form.email || !form.password}>{busy ? <><Spinner /> Checking…</> : "Continue"}</button>
            <Link className="rd-link" to="/forgot-password">Forgot password?</Link>
          </form>
        ) : (
          <form onSubmit={submitCode} noValidate>
            <p className="muted">We emailed a 6-digit code to <b>{form.email}</b>.</p>
            <input className="rd-input" style={{ font: "700 1.6rem var(--font-body)", letterSpacing: ".5rem", textAlign: "center" }} inputMode="numeric" autoComplete="one-time-code" maxLength={6} placeholder="••••••" aria-label="Verification code" value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} />
            {error && <p className="rd-err" role="alert">{error}</p>}
            <button className="rd-btn big block" disabled={busy || code.length !== 6}>{busy ? <><Spinner /> Verifying…</> : "Sign in"}</button>
            <button type="button" className="rd-btn line block" onClick={resend}>Send a new code</button>
          </form>
        )}
        <p className="muted" style={{ margin: 0 }}>New here? <Link className="rd-link" to="/delivery/apply">Apply to become a delivery partner</Link></p>
      </div>
    </div>
  );
}
