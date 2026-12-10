import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { describeCapacity, describePrices, formatWhen, routeLabel } from "../../format";
import type { ScheduleListItem, ScheduleType } from "../../types";

export function ScheduleListPage({ kind }: { kind: ScheduleType }) {
  const [items, setItems] = useState<ScheduleListItem[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const title = kind === "flight" ? "Flights" : "Buses";

  function load() {
    setLoading(true);
    api<ScheduleListItem[]>(`/api/schedules?schedule_type=${kind}`)
      .then(setItems)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load schedules"))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    load();
  }, [kind]);

  async function publish(id: number) {
    setError("");
    try {
      await api(`/api/schedules/${id}/publish`, { method: "POST" });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not publish");
    }
  }

  async function cancel(id: number) {
    setError("");
    try {
      await api(`/api/schedules/${id}/cancel`, { method: "POST" });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not cancel");
    }
  }

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Inventory</p>
          <h1>{title}</h1>
          <p className="lede">
            {kind === "flight"
              ? "Flight numbers and airline names label services this business operates or is authorized to sell."
              : "Bus schedules include the operator, boarding points, drop points, and seat types."}
          </p>
        </div>
        <Link className="button button-primary" to={`/admin/${kind}s/new`}>Add {kind}</Link>
      </header>
      {error && <p className="banner banner-error">{error}</p>}
      {loading ? <p className="muted">Loading…</p> : null}
      {!loading && items.length === 0 ? <p className="empty">No {kind}s yet.</p> : null}
      {!loading && items.length > 0 && (
        <div className="table-wrap panel">
          <table>
            <thead>
              <tr>
                <th>Route</th>
                <th>Departure</th>
                <th>Fare</th>
                <th>Seats</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id}>
                  <td>
                    <Link to={`/admin/${kind}s/${item.id}`}>{routeLabel(item.origin_city.code, item.destination_city.code)}</Link>
                    <div className="muted">
                      {kind === "flight" ? `${item.flight_number} · ${item.airline_name}` : item.operator_name}
                    </div>
                  </td>
                  <td>
                    {formatWhen(item.departure_local)}
                    <div className="muted">Arrives {formatWhen(item.arrival_local)}</div>
                  </td>
                  <td>{describePrices(item.prices)}</td>
                  <td>{describeCapacity(item.capacity)}</td>
                  <td><span className={`pill pill-${item.status}`}>{item.status}</span></td>
                  <td className="row-actions">
                    <Link to={`/admin/${kind}s/${item.id}`}>Edit</Link>
                    {item.status !== "published" && (
                      <button className="linkish" type="button" onClick={() => publish(item.id)}>Publish</button>
                    )}
                    {item.status !== "cancelled" && (
                      <button className="linkish" type="button" onClick={() => cancel(item.id)}>Cancel</button>
                    )}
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
