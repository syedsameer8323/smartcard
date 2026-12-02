import { useState } from "react";
import { useNavigate } from "react-router-dom";
import GoogleButton from "./GoogleButton.jsx";
import RolePickModal from "./RolePickModal.jsx";
import { useToast } from "./Toast.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { ROLE_HOME } from "../routes/ProtectedRoute.jsx";
import { parseApiError } from "../services/api.js";
import { setLastLogin } from "../utils/lastLogin.js";

/**
 * Google sign-in / sign-up. Existing accounts sign in as whatever role they already have. A brand-new Google
 * user is asked once to pick shop or sell (unless `intent` was already chosen on the page, as on sign-up).
 */
export default function GoogleSignIn({ text = "continue_with", intent, redirectTo, onError }) {
  const { googleLogin } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [pending, setPending] = useState(null); // { credential, name, email } while the role question is open
  const [busy, setBusy] = useState(false);

  const finish = ({ user, created }) => {
    setLastLogin("google");
    const first = user.name.split(" ")[0];
    if (!created && intent && user.role !== intent) {
      toast.success(`You already have a ${user.role === "seller" ? "seller" : "shopper"} account with this email, so we signed you in to it.`);
    } else {
      toast.success(created ? `Welcome to SmartCart, ${first}!` : `Welcome back, ${first}!`);
    }
    navigate(redirectTo || ROLE_HOME[user.role], { replace: true });
  };

  const attempt = async (credential, chosen) => {
    onError?.("");
    setBusy(true);
    try {
      const result = await googleLogin({ credential, remember: true, intent: chosen });
      if (result.needsRole) { setPending({ credential, name: result.name, email: result.email }); return; }
      setPending(null);
      finish(result);
    } catch (error) {
      setPending(null);
      onError?.(parseApiError(error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <GoogleButton text={text} onCredential={(credential) => attempt(credential, intent)} onError={onError} />
      {pending && <RolePickModal name={pending.name} email={pending.email} busy={busy} onPick={(role) => attempt(pending.credential, role)} onCancel={() => setPending(null)} />}
    </>
  );
}
