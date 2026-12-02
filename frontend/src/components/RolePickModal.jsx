import { useEffect, useRef } from "react";
import "../styles/auth-glass.css";

/** Shown once to a brand-new Google user: shop or sell? */
export default function RolePickModal({ name, email, busy, onPick, onCancel }) {
  const first = useRef(null);
  useEffect(() => {
    first.current?.focus();
    const onKey = (e) => e.key === "Escape" && !busy && onCancel();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [busy, onCancel]);
  const hello = name ? `Welcome, ${name.split(" ")[0]}!` : "Welcome!";
  return (
    <div className="gl-modal-back" onMouseDown={(e) => e.target === e.currentTarget && !busy && onCancel()}>
      <div className="gl-modal" role="dialog" aria-modal="true" aria-labelledby="rp-title">
        <h3 id="rp-title">{hello} How will you use SmartCart?</h3>
        <p>We don't have an account for <b>{email}</b> yet. Choose one to create it. An account is either a shopper or a seller, so to do both you would use two email addresses.</p>
        <div className="gl-choices">
          <button ref={first} type="button" disabled={busy} onClick={() => onPick("customer")}><b>Shop</b><span>Browse, buy and track your orders</span></button>
          <button type="button" disabled={busy} onClick={() => onPick("seller")}><b>Sell</b><span>Open a store. New stores are approved by our team first.</span></button>
        </div>
        <button type="button" className="gl-link" disabled={busy} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}
