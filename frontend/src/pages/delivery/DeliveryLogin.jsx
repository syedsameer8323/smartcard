import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import AuthLayout from "../../components/AuthLayout.jsx";
import TextField from "../../components/TextField.jsx";
import PasswordInput from "../../components/PasswordInput.jsx";
import RecaptchaV2 from "../../components/RecaptchaV2.jsx";
import Spinner from "../../components/Spinner.jsx";
import { DEVICE_KEY, useAuth } from "../../context/AuthContext.jsx";
import { ROLE_HOME } from "../../routes/ProtectedRoute.jsx";
import { parseApiError } from "../../services/api.js";

const RIDER_POINTS = ["Earn for every parcel you deliver", "Go on duty whenever it suits you", "Live routes and clear payouts"];

/** Rider sign-in, in the same glass style as the shopper login. "Remember this phone" skips the emailed code for 30 days. */
export default function DeliveryLogin() {
  const { login, verifyLoginOTP, resendLoginOTP, acceptSession } = useAuth();
  const navigate = useNavigate();
  const [step, setStep] = useState("password");
  const [form, setForm] = useState({ email: "", password: "" });
  const [remember, setRemember] = useState(true);
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [captcha, setCaptcha] = useState(null);
  const captchaRef = useRef(null);

  const finish = (user) => navigate(ROLE_HOME[user.role] || "/", { replace: true });

  const submitPassword = async (e) => {
    e.preventDefault();
    setError(""); setNotice("");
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
    setError(""); setNotice("");
    setBusy(true);
    try {
      finish(await verifyLoginOTP({ challenge_id: challenge, code, remember: true, remember_device: remember }));
    } catch (err) { setError(parseApiError(err).message); } finally { setBusy(false); }
  };

  const resend = async () => {
    try { await resendLoginOTP(challenge); setError(""); setNotice("A new code is on its way."); } catch (err) { setError(parseApiError(err).message); }
  };

  const onPassword = step === "password";

  return (
    <AuthLayout
      kicker="SmartCart Riders"
      heading={<>Deliver. Earn. <em>Repeat.</em></>}
      blurb="Sign in to see your next delivery, follow the route and track what you've earned."
      points={RIDER_POINTS}
      title={onPassword ? "Delivery partner sign in" : "Enter your code"}
      subtitle={onPassword ? "Use the account you applied with." : "One more step to keep your account safe."}
      footer={<>New here? <Link to="/delivery/apply">Apply to become a delivery partner</Link><br />Shopping instead? <Link to="/login">Customer sign in</Link></>}
    >
      {notice && <div className="alert alert-success" role="status">{notice}</div>}
      {error && <div className="alert alert-error" role="alert">{error}</div>}
      {onPassword ? (
        <form onSubmit={submitPassword} noValidate>
          <TextField id="dl-email" label="Email" type="email" autoComplete="username" inputMode="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <PasswordInput id="dl-pw" label="Password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} autoComplete="current-password" />
          <div className="row-between">
            <label className="check">
              <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
              Remember this phone for 30 days
            </label>
            <Link to="/forgot-password" className="small">Forgot Password?</Link>
          </div>
          <p className="gl-hint">Remembered phones don't need an emailed code each time.</p>
          <RecaptchaV2 ref={captchaRef} onChange={setCaptcha} onError={setError} />
          <button className="btn btn-primary btn-block" disabled={busy || !form.email || !form.password}>{busy ? <><Spinner /> Checking…</> : "Continue"}</button>
        </form>
      ) : (
        <form onSubmit={submitCode} noValidate>
          <p className="muted" style={{ marginTop: 0 }}>We emailed a 6-digit code to <b>{form.email}</b>.</p>
          <div className="field">
            <input className="input gl-otp" inputMode="numeric" autoComplete="one-time-code" maxLength={6} placeholder="••••••" aria-label="Verification code" value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} />
          </div>
          <button className="btn btn-primary btn-block" disabled={busy || code.length !== 6}>{busy ? <><Spinner /> Verifying…</> : "Sign in"}</button>
          <button type="button" className="btn btn-outline btn-block" onClick={resend}>Send a new code</button>
        </form>
      )}
    </AuthLayout>
  );
}
