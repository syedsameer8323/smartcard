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

export default function Login() {
  const [form, setForm] = useState({ email: "", password: "", remember: false });
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [captchaToken, setCaptchaToken] = useState(null);
  const captchaRef = useRef(null);
  // const { login } = useAuth();
  const { login, acceptSession } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const notice = location.state?.message;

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
            // TEMPORARY (testing): admin gets a session straight away, without a code
      if (result.otp_required === false && result.access) {
        acceptSession(result, form.remember);
        navigate("/admin", { replace: true });
        return;
      }
      // end of temporary test code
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
      title="Welcome Back"
      subtitle="Sign in to continue your personalized shopping experience."
      footer={<>Don't have an account? <Link to="/register">Create Account</Link><br />Delivery partner? <Link to="/delivery/login">Rider sign in</Link> · <Link to="/delivery/apply">Apply to deliver</Link></>}
    >
      {notice && <div className="alert alert-success" role="status">{notice}</div>}
      {formError && <div className="alert alert-error" role="alert">{formError}</div>}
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

      <div className="auth-divider"><span>or</span></div>
      <GoogleSignIn redirectTo={location.state?.from?.pathname} onError={setFormError} />
    </AuthLayout>
  );
}
