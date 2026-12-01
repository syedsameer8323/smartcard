import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Spinner from "./Spinner.jsx";
import { Stars, StarInput } from "./Stars.jsx";
import { useToast } from "./Toast.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { parseApiError } from "../services/api.js";
import { reviewsApi } from "../services/shop.js";
import { useAsync } from "../utils/hooks.js";
import "../styles/phase3.css";

const SORTS = [["recent", "Most recent"], ["high", "Highest rated"], ["low", "Lowest rated"]];
const date = (iso) => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

function ReviewForm({ productId, existing, onSaved, onCancel }) {
  const toast = useToast();
  const [f, setF] = useState({ rating: existing?.rating || 0, title: existing?.title || "", body: existing?.body || "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    if (!f.rating) { setError("Please choose a star rating."); return; }
    setBusy(true); setError("");
    try {
      const { data } = await reviewsApi.save(productId, f);
      toast.success(data.message);
      onSaved();
    } catch (err) { setError(parseApiError(err).message); } finally { setBusy(false); }
  };
  return (
    <form className="review-form" onSubmit={submit} noValidate>
      <h3>{existing ? "Edit your review" : "Write a review"}</h3>
      <StarInput value={f.rating} onChange={(rating) => setF((x) => ({ ...x, rating }))} />
      <input className="ctl" placeholder="Headline (optional)" maxLength={100} value={f.title} onChange={(e) => setF((x) => ({ ...x, title: e.target.value }))} aria-label="Review headline" />
      <textarea className="ctl" rows={4} placeholder="What did you like or dislike? (optional)" maxLength={2000} value={f.body} onChange={(e) => setF((x) => ({ ...x, body: e.target.value }))} aria-label="Review text" />
      {error && <p className="field-error">{error}</p>}
      <div className="review-actions">
        <button className="btn btn-primary" disabled={busy}>{busy ? <><Spinner /> Saving…</> : existing ? "Update review" : "Submit review"}</button>
        {onCancel && <button type="button" className="btn btn-outline" onClick={onCancel}>Cancel</button>}
      </div>
    </form>
  );
}

export default function Reviews({ productId }) {
  const { user } = useAuth();
  const toast = useToast();
  const [sort, setSort] = useState("recent");
  const [star, setStar] = useState("");
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState(false);
  const list = useAsync(() => reviewsApi.list(productId, { sort, rating: star || undefined, page }), [productId, sort, star, page]);
  const mine = useAsync(() => (user?.role === "customer" ? reviewsApi.mine(productId) : Promise.resolve({ data: null })), [productId, user?.id]);
  useEffect(() => { setPage(1); }, [sort, star, productId]);

  const summary = list.data?.summary;
  const results = list.data?.results || [];
  const pages = Math.max(1, Math.ceil((list.data?.count || 0) / 6));
  const m = mine.data;
  const refresh = () => { setEditing(false); list.reload(); mine.reload(); };
  const remove = async () => {
    try { await reviewsApi.remove(productId); toast.success("Review deleted"); refresh(); } catch (e) { toast.error(parseApiError(e).message); }
  };

  return (
    <section className="section-block reviews" id="reviews" aria-labelledby="reviews-h">
      <div className="section-head"><h2 id="reviews-h">Customer reviews</h2></div>
      <div className="reviews-grid">
        <aside className="review-summary">
          {summary?.count ? (
            <>
              <div className="big-rating"><b>{Number(summary.average).toFixed(1)}</b><Stars value={summary.average} size={20} /><small>{summary.count} review{summary.count > 1 ? "s" : ""}</small></div>
              <ul className="dist">
                {[5, 4, 3, 2, 1].map((n) => (
                  <li key={n}>
                    <button type="button" className={star === String(n) ? "on" : ""} onClick={() => setStar(star === String(n) ? "" : String(n))} aria-pressed={star === String(n)} aria-label={`${summary.distribution[n]} reviews with ${n} stars`}>
                      <span>{n}★</span><i><em style={{ width: `${(summary.distribution[n] / summary.count) * 100}%` }} /></i><span>{summary.distribution[n]}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          ) : <p className="muted">No reviews yet. Be the first to share your experience.</p>}

          {user?.role === "customer" && m && (
            m.can_review
              ? (editing || !m.review
                ? <ReviewForm productId={productId} existing={m.review} onSaved={refresh} onCancel={m.review ? () => setEditing(false) : undefined} />
                : <div className="my-review"><b>Your review</b><Stars value={m.review.rating} />{m.is_hidden && <small className="muted">An admin has hidden this review.</small>}
                    <div className="review-actions"><button className="btn btn-outline btn-sm" onClick={() => setEditing(true)}>Edit</button><button className="btn btn-outline btn-sm" onClick={remove}>Delete</button></div></div>)
              : <p className="muted review-note">{m.reason}</p>
          )}
          {!user && <p className="muted review-note"><Link to="/login">Sign in</Link> to review products you've bought.</p>}
        </aside>

        <div className="review-list">
          {summary?.count > 0 && (
            <div className="review-tools">
              <label>Sort <select className="sort-select" value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort reviews">{SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
              {star && <button className="btn btn-ghost btn-sm" onClick={() => setStar("")}>{star}★ only ✕</button>}
            </div>
          )}
          {list.loading && !list.data ? <Spinner /> : results.length === 0 && summary?.count > 0 ? <p className="muted">No reviews match this filter.</p> : null}
          {results.map((r) => (
            <article key={r.id} className="review-card">
              <header><Stars value={r.rating} /><b>{r.title || `${r.rating} out of 5`}</b></header>
              <small className="muted">{r.reviewer} · {date(r.created_at)}{r.verified && <span className="verified">✓ Verified purchase</span>}</small>
              {r.body && <p>{r.body}</p>}
            </article>
          ))}
          {pages > 1 && (
            <div className="review-pager">
              <button className="btn btn-outline btn-sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
              <span>Page {page} of {pages}</span>
              <button className="btn btn-outline btn-sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
