import { useEffect, useRef, useState, forwardRef, useImperativeHandle } from "react";
import "../styles/recaptcha.css";

const SCRIPT_URL = "https://www.google.com/recaptcha/api.js?render=explicit";
const SITE_KEY = import.meta.env.VITE_RECAPTCHA_SITE_KEY || "";

let scriptPromise;
function loadRecaptchaScript() {
  if (window.grecaptcha?.render) return Promise.resolve();
  if (!scriptPromise) {
    scriptPromise = new Promise((resolve, reject) => {
      const existing = document.querySelector(`script[src^="https://www.google.com/recaptcha/api.js"]`);
      if (existing) {
        existing.addEventListener("load", () => resolve());
        existing.addEventListener("error", () => reject(new Error("Could not load reCAPTCHA.")));
        if (window.grecaptcha?.render) resolve();
        return;
      }
      const script = document.createElement("script");
      script.src = SCRIPT_URL;
      script.async = true;
      script.defer = true;
      script.onload = () => resolve();
      script.onerror = () => {
        scriptPromise = null;
        reject(new Error("Could not load reCAPTCHA."));
      };
      document.head.appendChild(script);
    });
  }
  return scriptPromise;
}

/**
 * Google reCAPTCHA v2 checkbox.
 * Exposes reset() via ref. Calls onChange(token|null) when the user completes or expires the challenge.
 */
const RecaptchaV2 = forwardRef(function RecaptchaV2({ onChange, onError }, ref) {
  const hostRef = useRef(null);
  const widgetId = useRef(null);
  const [state, setState] = useState(SITE_KEY ? "loading" : "missing");

  useImperativeHandle(ref, () => ({
    reset() {
      try {
        if (widgetId.current != null && window.grecaptcha) {
          window.grecaptcha.reset(widgetId.current);
        }
      } catch {
        /* ignore */
      }
      onChange?.(null);
    },
    getToken() {
      try {
        if (widgetId.current != null && window.grecaptcha) {
          return window.grecaptcha.getResponse(widgetId.current) || null;
        }
      } catch {
        /* ignore */
      }
      return null;
    },
  }));

  useEffect(() => {
    if (!SITE_KEY) return undefined;
    let cancelled = false;

    loadRecaptchaScript()
      .then(() => {
        if (cancelled || !hostRef.current) return;
        const render = () => {
          if (cancelled || !hostRef.current || widgetId.current != null) return;
          widgetId.current = window.grecaptcha.render(hostRef.current, {
            sitekey: SITE_KEY,
            theme: "light",
            size: "normal",
            callback: (token) => onChange?.(token || null),
            "expired-callback": () => onChange?.(null),
            "error-callback": () => {
              onChange?.(null);
              onError?.("CAPTCHA failed to load. Please refresh and try again.");
            },
          });
          setState("ready");
        };
        if (window.grecaptcha?.render) {
          window.grecaptcha.ready(render);
        } else {
          // fallback
          const t = window.setInterval(() => {
            if (window.grecaptcha?.render) {
              window.clearInterval(t);
              window.grecaptcha.ready(render);
            }
          }, 50);
          window.setTimeout(() => window.clearInterval(t), 10000);
        }
      })
      .catch((err) => {
        if (cancelled) return;
        setState("error");
        onError?.(err.message || "Could not load reCAPTCHA.");
      });

    return () => {
      cancelled = true;
    };
    // intentionally once on mount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (state === "missing") {
    return (
      <p className="recaptcha-note" role="note">
        CAPTCHA is not configured. Add <code>VITE_RECAPTCHA_SITE_KEY</code> to <code>frontend/.env</code>.
      </p>
    );
  }

  return (
    <div className="recaptcha-wrap">
      <div ref={hostRef} className="recaptcha-host" />
      {state === "loading" && (
        <div className="recaptcha-skeleton" aria-hidden="true">
          Loading verification…
        </div>
      )}
    </div>
  );
});

export default RecaptchaV2;
export { SITE_KEY as RECAPTCHA_SITE_KEY };
