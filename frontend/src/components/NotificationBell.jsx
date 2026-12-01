import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import Icon from "./Icon.jsx";
import { notificationsApi } from "../services/shop.js";
import "../styles/phase3b.css";

const ago = (iso) => {
  const mins = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 1440) return `${Math.round(mins / 60)} h ago`;
  return new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short" });
};

/** Bell in the customer header: unread count, latest notifications, polls once a minute. */
export default function NotificationBell() {
  const [data, setData] = useState({ unread: 0, results: [] });
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const navigate = useNavigate();
  const load = useCallback(() => notificationsApi.list().then(({ data: d }) => setData(d)).catch(() => {}), []);

  useEffect(() => {
    load();
    const t = window.setInterval(() => { if (document.visibilityState === "visible") load(); }, 60000);
    return () => window.clearInterval(t);
  }, [load]);
  useEffect(() => {
    if (!open) return undefined;
    const outside = (e) => ref.current && !ref.current.contains(e.target) && setOpen(false);
    const keys = (e) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", outside); document.addEventListener("keydown", keys);
    return () => { document.removeEventListener("mousedown", outside); document.removeEventListener("keydown", keys); };
  }, [open]);

  const toggle = () => { setOpen((o) => !o); if (!open) load(); };
  const readAll = async () => { try { const { data: d } = await notificationsApi.read({ all: true }); setData((x) => ({ unread: d.unread, results: x.results.map((n) => ({ ...n, is_read: true })) })); } catch { /* ignore */ } };
  const openOne = async (n) => {
    setOpen(false);
    if (!n.is_read) { notificationsApi.read({ ids: [n.id] }).then(({ data: d }) => setData((x) => ({ unread: d.unread, results: x.results.map((m) => (m.id === n.id ? { ...m, is_read: true } : m)) }))).catch(() => {}); }
    if (n.link) navigate(n.link);
  };

  return (
    <div className="notif" ref={ref}>
      <button type="button" className="icon-btn badge-wrap" onClick={toggle} aria-haspopup="true" aria-expanded={open} aria-label={`Notifications, ${data.unread} unread`}>
        <Icon name="bell" />{data.unread > 0 && <span className="count">{data.unread > 9 ? "9+" : data.unread}</span>}
      </button>
      {open && (
        <div className="notif-panel" role="dialog" aria-label="Notifications">
          <div className="notif-head"><b>Notifications</b>{data.unread > 0 && <button type="button" className="btn btn-ghost btn-sm" onClick={readAll}>Mark all read</button>}</div>
          {data.results.length === 0 ? <p className="muted notif-empty">You're all caught up.</p> : (
            <ul>{data.results.map((n) => (
              <li key={n.id}><button type="button" className={n.is_read ? "" : "unread"} onClick={() => openOne(n)}>
                <b>{n.title}</b>{n.message && <span>{n.message}</span>}<small>{ago(n.created_at)}</small>
              </button></li>
            ))}</ul>
          )}
        </div>
      )}
    </div>
  );
}
