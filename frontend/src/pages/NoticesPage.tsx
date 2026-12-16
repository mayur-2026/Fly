import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { formatWhen } from "../format";
import type { NoticeList } from "../types";
import { CustomerShell } from "./CustomerShell";

export function NoticesPage() {
  const { user } = useAuth();
  const [data, setData] = useState<NoticeList | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!user) return;
    api<NoticeList>("/api/notices/read", { method: "POST" })
      .then(setData)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load notices"));
  }, [user]);

  return (
    <CustomerShell title="Notices">
      {!user ? (
        <section className="panel hold-panel">
          <p className="muted">Sign in to view account notices, or view your bookings under Tickets.</p>
          <div className="form-actions">
            <Link className="button button-primary" to="/login">
              Sign in
            </Link>
            <Link className="button button-ghost" to="/app/tickets">
              View tickets
            </Link>
          </div>
        </section>
      ) : (
        <>
          {error && <p className="banner banner-error">{error}</p>}
          {!data && !error ? <p className="muted">Loading notices…</p> : null}
          {data && data.items.length === 0 ? <p className="empty">No notices yet.</p> : null}
          <div className="card-list">
            {data?.items.map((item) => (
              <article className="result-card" key={item.id}>
                <div>
                  <h2>{item.title}</h2>
                  <p>{item.body}</p>
                  <p className="muted">{formatWhen(item.created_at)}</p>
                </div>
              </article>
            ))}
          </div>
        </>
      )}
    </CustomerShell>
  );
}
