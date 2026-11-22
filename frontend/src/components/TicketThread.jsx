import { useState } from "react";

const fmt = (iso) => new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

/** Messages of a support ticket plus a reply box. `onSend(body)` must return a promise. */
export default function TicketThread({ messages, onSend, disabled, placeholder = "Write a reply…", extra }) {
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const send = async (e) => {
    e.preventDefault();
    if (!body.trim() || busy) return;
    setBusy(true);
    try { await onSend(body.trim()); setBody(""); } finally { setBusy(false); }
  };
  return (
    <div className="ticket-thread">
      {messages.map((m) => (
        <div key={m.id} className={`ticket-msg ${m.is_staff ? "staff" : "mine"}`}>
          <div className="ticket-meta"><b>{m.author_name}</b><small>{fmt(m.created_at)}</small></div>
          <p>{m.body}</p>
        </div>
      ))}
      {!disabled && (
        <form onSubmit={send} className="ticket-reply">
          <textarea className="ctl" rows={3} maxLength={2000} placeholder={placeholder} value={body} onChange={(e) => setBody(e.target.value)} aria-label="Reply" />
          <div className="adm-actions">{extra}<button className="btn btn-primary" disabled={busy || !body.trim()}>{busy ? "Sending…" : "Send"}</button></div>
        </form>
      )}
    </div>
  );
}
