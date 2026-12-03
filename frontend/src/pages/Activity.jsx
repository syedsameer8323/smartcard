import { useState } from "react";
import ExportMenu from "../components/ExportMenu.jsx";
import Icon from "../components/Icon.jsx";
import { useToast } from "../components/Toast.jsx";
import { EmptyState, PageHeader, Pagination, Skeleton } from "../components/ui.jsx";
import { saveBlob } from "../services/admin.js";
import { authApi, parseApiError } from "../services/api.js";
import { useAsync } from "../utils/hooks.js";
import "../styles/phase5.css";

const FILTERS = [["", "All"], ["security", "Sign-in & security"], ["account", "Profile"], ["order", "Orders & returns"], ["support", "Support"]];
const ICONS = { security: "shield", account: "user", order: "box", support: "ticket" };
const PAGE_SIZE = 15;

const when = (iso) => new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" });

/** "My activity": the signed-in person's own history. Shared by customers, sellers, admins and delivery partners. */
export default function Activity() {
  const toast = useToast();
  const [kind, setKind] = useState("");
  const [page, setPage] = useState(1);
  const [busy, setBusy] = useState("");
  const res = useAsync(() => authApi.activity({ kind: kind || undefined, page }), [kind, page]);
  const rows = res.data?.results || [];

  const download = async (fmt) => {
    setBusy(fmt);
    try {
      const { data } = await authApi.exportActivity({ kind: kind || undefined, file_format: fmt });
      saveBlob(data, `my-activity.${fmt}`);
    } catch (e) { toast.error(parseApiError(e).message || "Couldn't download your history"); } finally { setBusy(""); }
  };

  return (
    <>
      <PageHeader title="Activity history" subtitle="Sign-ins, security changes, orders and support requests on your account."
        actions={<ExportMenu onExport={download} busy={busy} label="Download" />} />
      <section className="panel flush">
        <div className="activity-filters" role="group" aria-label="Filter activity">
          {FILTERS.map(([value, label]) => <button key={value || "all"} type="button" aria-pressed={kind === value} onClick={() => { setKind(value); setPage(1); }}>{label}</button>)}
        </div>
        {res.error ? <EmptyState icon="alert" title="Couldn't load your activity" text={res.error} action={<button className="btn btn-primary" onClick={res.reload}>Try again</button>} />
          : res.loading && !res.data ? <div style={{ padding: "1rem" }}>{[1, 2, 3, 4].map((i) => <Skeleton key={i} className="sk-line" />)}</div>
          : rows.length === 0 ? <EmptyState icon="list" title="Nothing here yet" text="Your sign-ins, orders and account changes will show up here." />
          : (
            <ul className="activity-list">
              {rows.map((a) => (
                <li className="activity-item" key={a.id}>
                  <span className="activity-ico" aria-hidden="true"><Icon name={ICONS[a.kind] || "list"} size={17} /></span>
                  <div><b>{a.description}</b>{(a.device || a.ip_address) && <small>{[a.device, a.ip_address].filter(Boolean).join(" · ")}</small>}</div>
                  <time className="activity-when" dateTime={a.created_at}>{when(a.created_at)}</time>
                </li>
              ))}
            </ul>
          )}
        {res.data && <Pagination page={page} count={res.data.count} pageSize={PAGE_SIZE} onChange={setPage} />}
      </section>
    </>
  );
}
