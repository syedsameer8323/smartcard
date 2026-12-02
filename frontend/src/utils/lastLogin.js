// Remembers which sign-in method was used last on this device, to show a "Last used" badge.
const KEY = "smartcart_last_login";

export function getLastLogin() {
  try { const v = localStorage.getItem(KEY); return v === "google" || v === "email" ? v : ""; } catch { return ""; }
}

export function setLastLogin(method) {
  try { localStorage.setItem(KEY, method); } catch { /* private mode: ignore */ }
}
