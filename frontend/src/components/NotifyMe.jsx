import { useEffect, useState } from "react";
import Icon from "./Icon.jsx";
import Spinner from "./Spinner.jsx";
import { useToast } from "./Toast.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { parseApiError } from "../services/api.js";
import { stockAlertApi } from "../services/shop.js";
import "../styles/phase3b.css";

/** 'Notify me when back in stock' button shown on sold-out products. */
export default function NotifyMe({ productId }) {
  const { user } = useAuth();
  const toast = useToast();
  const [on, setOn] = useState(null); // null = still loading
  const [busy, setBusy] = useState(false);
  const customer = user?.role === "customer";
  useEffect(() => {
    if (!customer) return undefined;
    let alive = true;
    stockAlertApi.get(productId).then(({ data }) => alive && setOn(data.subscribed)).catch(() => alive && setOn(false));
    return () => { alive = false; };
  }, [productId, customer]);
  if (!customer) return null;
  const toggle = async () => {
    setBusy(true);
    try {
      if (on) { await stockAlertApi.unsubscribe(productId); setOn(false); toast.success("We won't notify you"); }
      else { const { data } = await stockAlertApi.subscribe(productId); setOn(true); toast.success(data.message); }
    } catch (e) { toast.error(parseApiError(e).message); } finally { setBusy(false); }
  };
  return (
    <button type="button" className="btn btn-outline btn-lg notify-btn" onClick={toggle} disabled={busy || on === null} aria-pressed={!!on}>
      {busy ? <Spinner /> : <Icon name={on ? "check" : "bell"} size={18} />}{on ? "We'll notify you" : "Notify me when available"}
    </button>
  );
}
