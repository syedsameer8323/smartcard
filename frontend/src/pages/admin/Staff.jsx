import { useState } from "react";
import { useToast } from "../../components/Toast.jsx";
import { ConfirmModal, EmptyState, PageHeader, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";
import { shortDate } from "../../utils/format.js";

const LEVEL = { super: "Super admin", support: "Support staff" };

export default function Staff() {
  const toast = useToast();
  const res = useAsync(() => adminApi.staff(), []);
  const rows = Array.isArray(res.data) ? res.data : [];
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);

  const run = async (fn, msg) => { setBusy(true); try { await fn(); toast.success(msg); setForm(null); res.reload(); } catch (e) { toast.error(errorText(e)); } finally { setBusy(false); } };

  return (
    <>
      <PageHeader title="Staff" subtitle="Admin accounts and what they can do" actions={<button className="btn btn-primary" onClick={() => setForm({ name: "", email: "", password: "", level: "support" })}>Add staff</button>} />
      <section className="panel flush">
        <p className="muted small pad">Super admins can change anything. Support staff can view orders, users, sellers and products and answer support tickets, but cannot change data, see finance or settings.</p>
        {res.error ? <EmptyState icon="alert" title="Couldn't load staff" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div className="pad"><Skeleton className="sk-hero" /></div>
          : <div className="table-wrap"><table className="table">
            <thead><tr><th>Person</th><th>Access</th><th>Status</th><th>Added</th><th /></tr></thead>
            <tbody>{rows.map((u) => (
              <tr key={u.id}>
                <td><b>{u.name}</b><span className="adm-sub">{u.email}</span></td>
                <td><select className="ctl" value={u.level} disabled={busy} aria-label={`Access for ${u.name}`} onChange={(e) => run(() => adminApi.updateStaff(u.id, { level: e.target.value }), "Access updated")}>{Object.entries(LEVEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></td>
                <td><span className={`status ${u.is_active ? "adm-s-active" : "adm-s-blocked"}`}>{u.is_active ? "Active" : "Disabled"}</span></td>
                <td>{shortDate(u.created_at)}</td>
                <td><button className="btn btn-outline btn-sm" disabled={busy} onClick={() => run(() => adminApi.updateStaff(u.id, { is_active: !u.is_active }), u.is_active ? "Account disabled" : "Account enabled")}>{u.is_active ? "Disable" : "Enable"}</button></td>
              </tr>
            ))}</tbody>
          </table></div>}
      </section>

      {form && <ConfirmModal title="Add a staff account" message="They sign in with this email and password. Share the password securely and ask them to keep it private." confirmLabel="Create account" busy={busy} confirmDisabled={!form.name.trim() || !form.email.trim() || !form.password} onClose={() => setForm(null)} onConfirm={() => run(() => adminApi.createStaff(form), "Staff account created")}>
        <div className="adm-field"><label htmlFor="st-name">Name</label><input id="st-name" className="ctl" maxLength={150} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="st-email">Email</label><input id="st-email" className="ctl" type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="st-pass">Password</label><input id="st-pass" className="ctl" type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></div>
        <div className="adm-field"><label htmlFor="st-level">Access</label><select id="st-level" className="ctl" value={form.level} onChange={(e) => setForm({ ...form, level: e.target.value })}>{Object.entries(LEVEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
      </ConfirmModal>}
    </>
  );
}
