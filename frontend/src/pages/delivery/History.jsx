import { useState } from "react";
import { Pagination } from "../../components/ui.jsx";
import { deliveryApi } from "../../services/shop.js";
import { money } from "../../utils/format.js";
import { useAsync } from "../../utils/hooks.js";

const RANGES = [["today", "Today"], ["7d", "7 days"], ["30d", "30 days"], ["all", "All"]];
const STATE = { delivered: ["Delivered", ""], cancelled: ["Cancelled", "bad"], returned: ["Returned", "warn"] };

export default function RiderHistory() {
  const [range, setRange] = useState("7d");
  const [page, setPage] = useState(1);
  const res = useAsync(() => deliveryApi.history({ range, page }), [range, page]);
  const rows = res.data?.results || [];
  return (
    <>
      <h1>History</h1>
      <div className="rd-chips" role="group" aria-label="Time range">
        {RANGES.map(([v, l]) => <button key={v} aria-pressed={range === v} onClick={() => { setRange(v); setPage(1); }}>{l}</button>)}
      </div>
      {res.error ? <div className="rd-card"><b className="rd-err">Couldn't load history</b><button className="rd-btn soft" onClick={res.reload}>Try again</button></div>
        : res.data && rows.length === 0 ? <div className="rd-card rd-empty"><span>📦</span><b>Nothing here yet</b><small>Finished deliveries in this period will appear here.</small></div>
        : (
          <div className="rd-list">
            {rows.map((r) => {
              const [label, tone] = STATE[r.status] || [r.status, "warn"];
              return (
                <div className="rd-card" key={r.id}>
                  <div className="rd-row"><b>{r.order_code}</b><span className={`rd-pill ${tone}`}>{label}</span></div>
                  <small className="muted">📍 {r.address || "Address not available"}</small>
                  <div className="rd-row"><small className="muted">{new Date(r.finished_at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })} · {r.items} item{r.items === 1 ? "" : "s"}</small>
                    {r.status === "delivered" && <b>+{money(r.fee)}</b>}</div>
                </div>
              );
            })}
          </div>
        )}
      {res.data && <Pagination page={page} count={res.data.count} pageSize={res.data.page_size} onChange={setPage} />}
    </>
  );
}
