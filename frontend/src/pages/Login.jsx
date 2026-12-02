import { useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import AuthLayout from "../components/AuthLayout.jsx";
import TextField from "../components/TextField.jsx";
import PasswordInput from "../components/PasswordInput.jsx";
import Spinner from "../components/Spinner.jsx";
import GoogleSignIn from "../components/GoogleSignIn.jsx";
import RecaptchaV2 from "../components/RecaptchaV2.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { parseApiError } from "../services/api.js";
import { validateLogin } from "../utils/validation.js";
import { getLastLogin } from "../utils/lastLogin.js";
import "../styles/motion.css";

const MailIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="3" /><path d="m4 7 8 6 8-6" /></svg>
);

export default function Login() {
  const [form, setForm] = useState({ email: "", password: "", remember: false });
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [captchaToken, setCaptchaToken] = useState(null);
  const captchaRef = useRef(null);
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const notice = location.state?.message;
  // "choose" = pick Google or email; "email" = the email + password form (shown straight away after sign-up)
  const [mode, setMode] = useState(notice ? "email" : "choose");
  const lastUsed = getLastLogin();

  const set = (event) => {
    const { name, value, type, checked } = event.target;
    setForm((current) => ({ ...current, [name]: type === "checkbox" ? checked : value }));
    setErrors((current) => ({ ...current, [name]: undefined }));
  };

  const onSubmit = async (event) => {
    event.preventDefault();
    setFormError("");
    const validationErrors = validateLogin(form);
    setErrors(validationErrors);
    if (Object.keys(validationErrors).length) return;

    const token = captchaToken || captchaRef.current?.getToken?.();
    if (!token) {
      setFormError("Please complete the \"I'm not a robot\" verification.");
      return;
    }

    setSubmitting(true);
    try {
      const result = await login({
        email: form.email.trim(),
        password: form.password,
        recaptcha_token: token,
      });
      if (result.otp_required && result.challenge_id) {
        navigate("/verify-otp", {
          replace: true,
          state: {
            challengeId: result.challenge_id,
            emailHint: result.email_hint,
            remember: form.remember,
            from: location.state?.from,
          },
        });
        return;
      }
      throw new Error("The server did not start email verification. Please try again.");
    } catch (error) {
      const { message, fieldErrors } = parseApiError(error);
      setFormError(error.message && !error.response ? error.message : message);
      setErrors(fieldErrors);
      captchaRef.current?.reset?.();
      setCaptchaToken(null);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthLayout
      title={mode === "email" ? "Sign in with email" : "Welcome back"}
      subtitle={mode === "email" ? "Enter your email and password to continue." : "Choose how you'd like to continue."}
      footer={mode === "email" ? <>Don't have an account? <Link to="/register">Create Account</Link></> : null}
    >
      {notice && <div className="alert alert-success" role="status">{notice}</div>}
      {formError && <div className="alert alert-error" role="alert">{formError}</div>}

      {mode === "choose" ? (
        <div className="auth-methods">
          <div className="method-row">
            <GoogleSignIn redirectTo={location.state?.from?.pathname} onError={setFormError} />
            {lastUsed === "google" && <span className="last-used">Last used</span>}
          </div>
          <div className="method-row">
            <button type="button" className="btn btn-outline btn-lg btn-block method-btn" onClick={() => { setFormError(""); setMode("email"); }}>
              <MailIcon />Continue with email
            </button>
            {lastUsed === "email" && <span className="last-used">Last used</span>}
          </div>
          <div className="auth-divider"><span>New to SmartCart?</span></div>
          <Link to="/register" className="btn btn-primary btn-lg btn-block">Create a new account</Link>
          <p className="auth-fine">Sellers and shoppers both start here. You'll pick your account type when you sign up with email.</p>
        </div>
      ) : (
        <>
          <button type="button" className="back-link" onClick={() => { setFormError(""); setMode("choose"); }}>← Other ways to sign in</button>
          <form onSubmit={onSubmit} noValidate>
            <TextField id="email" label="Email" type="email" autoComplete="email" value={form.email} onChange={set} error={errors.email} />
            <PasswordInput id="password" label="Password" autoComplete="current-password" value={form.password} onChange={set} error={errors.password} />
            <div className="row-between">
              <label className="check">
                <input type="checkbox" name="remember" checked={form.remember} onChange={set} />
                Remember me
              </label>
              <Link to="/forgot-password" className="small">Forgot Password?</Link>
            </div>
            <RecaptchaV2
              ref={captchaRef}
              onChange={setCaptchaToken}
              onError={setFormError}
            />
            <button className="btn btn-primary btn-block" disabled={submitting}>
              {submitting ? <><Spinner /> Sending verification code…</> : "Continue"}
            </button>
          </form>
        </>
      )}
    </AuthLayout>
  );
}
