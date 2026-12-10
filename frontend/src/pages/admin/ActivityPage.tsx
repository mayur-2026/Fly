import { useEffect, useState } from "react";
import { api } from "../../api";
import { formatWhen } from "../../format";
import type { AuditEvent } from "../../types";

export function ActivityPage() {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    api<AuditEvent[]>("/api/admin/activity")
      .then(setEvents)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load activity"));
  }, []);

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Activity</p>
          <h1>Payments and cancellations</h1>
          <p className="lede">Confirmations, cancellation requests, refund results, and refund-rule changes.</p>
        </div>
      </header>
      {error && <p className="banner banner-error">{error}</p>}
      {events.length === 0 && !error ? <p className="muted">Loading activity…</p> : null}
      {events.length > 0 && (
        <div className="table-wrap panel">
          <table>
            <thead>
              <tr>
                <th>When</th>
                <th>Who</th>
                <th>What</th>
              </tr>
            </thead>
            <tbody>
              {events.map((event) => (
                <tr key={event.id}>
                  <td>{formatWhen(event.created_at)}</td>
                  <td>{event.actor_name}</td>
                  <td>
                    {event.summary}
                    {event.booking_code ? <div className="muted">{event.booking_code}</div> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
