import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { authApi, refreshAccessToken, tokenStorage } from "../services/api.js";
import { useToast } from "../components/Toast.jsx";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const toast = useToast();

  const getCurrentUser = useCallback(async () => {
    const { data } = await authApi.me();
    setUser(data.user);
    return data.user;
  }, []);

  useEffect(() => {
    (async () => {
      if (tokenStorage.get("access") || tokenStorage.get("refresh")) {
        try {
          await getCurrentUser();
        } catch {
          tokenStorage.clear();
          setUser(null);
        }
      }
      setLoading(false);
    })();
  }, [getCurrentUser]);

  useEffect(() => {
    const onExpired = () => {
      setUser(null);
      toast.error("Your session has expired. Please log in again.");
    };
    window.addEventListener("auth:expired", onExpired);
    return () => window.removeEventListener("auth:expired", onExpired);
  }, [toast]);

  // First stage: validate password and request an emailed OTP. No JWT is stored here.
  // Forward recaptcha_token so the backend can verify the CAPTCHA.
  const login = useCallback(async ({ email, password, recaptcha_token }) => {
    const payload = { email, password };
    if (recaptcha_token) payload.recaptcha_token = recaptcha_token;
    const { data } = await authApi.login(payload);
    return data;
  }, []);

  const verifyLoginOTP = useCallback(async ({ challenge_id, code, remember }) => {
    const { data } = await authApi.verifyLoginOTP({ challenge_id, code });
    tokenStorage.set(data.access, data.refresh, remember);
    setUser(data.user);
    return data.user;
  }, []);

  // "Continue with Google": the backend verifies the Google ID token and returns JWTs directly (no OTP).
  // A brand-new Google user is asked once whether they want to shop or sell: the first call then returns
  // { needsRole: true } (nothing is saved) and the caller repeats it with intent "customer" or "seller".
  const googleLogin = useCallback(async ({ credential, remember = true, intent }) => {
    const { data } = await authApi.googleLogin(credential, intent);
    if (data.needs_role) return { needsRole: true, name: data.name || "", email: data.email || "" };
    tokenStorage.set(data.access, data.refresh, remember);
    setUser(data.user);
    return { user: data.user, created: !!data.created };
  }, []);

  const resendLoginOTP = useCallback(async (challenge_id) => {
    const { data } = await authApi.resendLoginOTP({ challenge_id });
    return data;
  }, []);

  const register = useCallback(async (payload) => (await authApi.register(payload)).data, []);

  const logout = useCallback(async () => {
    const refresh = tokenStorage.get("refresh");
    try {
      if (refresh) await authApi.logout(refresh);
    } catch {
      // An expired/blacklisted token still means the local session should be cleared.
    }
    tokenStorage.clear();
    setUser(null);
  }, []);

  const value = useMemo(() => ({
    user,
    loading,
    isAuthenticated: !!user,
    login,
    verifyLoginOTP,
    googleLogin,
    resendLoginOTP,
    register,
    logout,
    getCurrentUser,
    refreshToken: refreshAccessToken,
  }), [user, loading, login, verifyLoginOTP, googleLogin, resendLoginOTP, register, logout, getCurrentUser]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export const useAuth = () => {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
};
