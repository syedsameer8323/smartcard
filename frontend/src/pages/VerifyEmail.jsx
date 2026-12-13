import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import AuthLayout from "../components/AuthLayout.jsx";
import Spinner from "../components/Spinner.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { useToast } from "../components/Toast.jsx";
import { parseApiError } from "../services/api.js";

/** Sign-up step 2: enter the code emailed to you. The account is only created once it is correct. */
export default function VerifyEmail() {
  const location = useLocation();
  const navigate = useNavigate();
  const { verifyRegistration, resendRegistrationOTP } = useAuth();
  const toast = useToast();
  const challengeId = location.state?.challengeId;
  const emailHint = location.state?.emailHint || "your email";

  const [code, setCode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [resending, setResending] = useState(false);
  const [resendSeconds, setResendSeconds] = useState(60);

  useEffect(() => {
    if (!challengeId) navigate("/register", { replace: true });
  }, [challengeId, navigate]);

  useEffect(() => {
    if (resendSeconds <= 0) return undefined;
    const timer = window.setTimeout(() => setResendSeconds((s) => s - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [resendSeconds]);

  const onSubmit = async (event) => {
    event.preventDefault();
    setError("");
    if (!/^\d{6}$/.test(code)) {
      setError("Enter the six-digit code from your email.");
      return;
    }
    setBusy(true);
    try {
      await verifyRegistration({ challenge_id: challengeId, code });
      toast.success("Email verified. Your account is ready.");
      navigate("/login", {
        replace: true,
        state: { message: "Email verified and account created. Check your inbox for a welcome email, then sign in." },
      });
    } catch (err) {
      const result = parseApiError(err);
      setError(result.message);
      // These end the sign-up for good, so send the person back to start again.
      if (result.status === 409 || result.status === 429) {
        window.setTimeout(() => navigate("/register", { replace: true }), 2500);
      }
    } finally {
      setBusy(false);
    }
  };

  const onResend = async () => {
    setError("");
    setResending(true);
    try {
      const result = await resendRegistrationOTP(challengeId);
      toast.success(result.message || "A new code has been sent.");
      setResendSeconds(60);
      setCode("");
    } catch (err) {
      setError(parseApiError(err).message);
    } finally {
      setResending(false);
    }
  };

  return (
    <AuthLayout
      title="Verify your email"
      subtitle={`Enter the six-digit code sent to ${emailHint} to create your account. The code expires in five minutes.`}
      footer={<>Wrong email? <Link to="/register">Start again</Link></>}
    >
      {error && <div className="alert alert-error" role="alert">{error}</div>}
      <form onSubmit={onSubmit} noValidate>
        <div className="field">
          <label className="label-like" htmlFor="signup-otp-code">Email verification code</label>
          <input
            id="signup-otp-code"
            className="input"
            type="text"
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9]*"
            maxLength={6}
            value={code}
            onChange={(event) => {
              setCode(event.target.value.replace(/\D/g, "").slice(0, 6));
              setError("");
            }}
            aria-describedby="signup-otp-help"
            autoFocus
          />
          <small id="signup-otp-help">Your account is created only after the code is verified. You have up to five attempts.</small>
        </div>
        <button className="btn btn-primary btn-block" disabled={busy || !challengeId}>
          {busy ? <><Spinner /> Verifying…</> : "Verify and Create Account"}
        </button>
      </form>
      <div className="otp-resend">
        {resendSeconds > 0 ? (
          <p className="small">You can request another code in {resendSeconds}s.</p>
        ) : (
          <button type="button" className="btn btn-secondary btn-block" onClick={onResend} disabled={resending}>
            {resending ? <><Spinner /> Sending…</> : "Resend code"}
          </button>
        )}
      </div>
    </AuthLayout>
  );
}
