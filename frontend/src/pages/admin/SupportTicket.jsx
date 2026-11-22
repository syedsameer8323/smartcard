import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import TicketThread from "../../components/TicketThread.jsx";
import { useToast } from "../../components/Toast.jsx";
import { EmptyState, PageHeader, Skeleton } from "../../components/ui.jsx";
import { adminApi, errorText } from "../../services/admin.js";
import { useAsync } from "../../utils/hooks.js";
import { TICKET_LABEL } from "./Support.jsx";

export default function SupportTicket() {
  const { id } = useParams();
  const toast = useToast();
  const res = useAsync(() => adminApi.ticket(id), [id]);
  const [data, setData] = useState(null);
  const [nextStatus, setNextStatus] = useState("");
  const ticket = data || res.data;

  const call = async (body, msg) => {
    try { const { data: next } = await adminApi.replyTicket(id, body); setData(next); setNextStatus(""); toast.success(msg); }
    catch (e) { toast.error(errorText(e)); throw e; }
  };

  if (res.error && !ticket) return <><PageHeader title="Ticket" /><EmptyState icon="alert" title="Couldn't load this ticket" text={res.error} action={<Link className="btn btn-primary" to="/admin/support">Back to support</Link>} /></>;
  if (!ticket) return <><PageHeader title="Ticket" /><Skeleton className="sk-hero" /></>;

  return (
    <>
      <PageHeader title={`#${ticket.id} ${ticket.subject}`} subtitle={`${ticket.user_name} (${ticket.user_role}) · ${ticket.user_email}${ticket.order_code ? ` · Order ${ticket.order_code}` : ""}`} actions={<Link className="btn btn-outline" to="/admin/support">All tickets</Link>} />
      <section className="panel">
        <p><span className={`status adm-s-${ticket.status}`}>{TICKET_LABEL[ticket.status]}</span></p>
        <TicketThread
          messages={ticket.messages}
          placeholder="Write a reply to the customer…"
          onSend={(body) => call({ body, status: nextStatus || undefined }, "Reply sent")}
          extra={<select className="ctl" value={nextStatus} onChange={(e) => setNextStatus(e.target.value)} aria-label="Set status with reply"><option value="">Waiting for customer</option><option value="resolved">Mark resolved</option><option value="closed">Close ticket</option><option value="open">Keep open</option></select>}
        />
        {ticket.status !== "closed" && <div className="adm-actions" style={{ marginTop: "1rem" }}>
          {ticket.status !== "resolved" && <button className="btn btn-outline btn-sm" onClick={() => call({ status: "resolved" }, "Marked resolved")}>Mark resolved</button>}
          <button className="btn btn-outline btn-sm" onClick={() => call({ status: "closed" }, "Ticket closed")}>Close ticket</button>
        </div>}
        {ticket.status === "closed" && <div className="adm-actions" style={{ marginTop: "1rem" }}><button className="btn btn-outline btn-sm" onClick={() => call({ status: "open" }, "Ticket reopened")}>Reopen</button></div>}
      </section>
    </>
  );
}
