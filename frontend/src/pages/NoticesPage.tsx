import { useEffect, useState } from "react";
import { api } from "../api";
import { formatWhen } from "../format";
import type { NoticeList } from "../types";
import { CustomerShell } from "./CustomerShell";

export function NoticesPage() {
  const [data, setData] = useState<NoticeList | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<NoticeList>("/api/notices/read", { method: "POST" })
      .then(setData)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load notices"));
  }, []);

  return (
    <CustomerShell title="Notices">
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
    </CustomerShell>
  );
}
