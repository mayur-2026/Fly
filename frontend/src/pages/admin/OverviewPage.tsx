import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { describeCapacity, formatWhen, routeLabel } from "../../format";
import type { ScheduleListItem, Summary } from "../../types";

export function OverviewPage() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [schedules, setSchedules] = useState<ScheduleListItem[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    Promise.all([api<Summary>("/api/admin/summary"), api<ScheduleListItem[]>("/api/schedules")])
      .then(([nextSummary, nextSchedules]) => {
        setSummary(nextSummary);
        setSchedules(nextSchedules.slice(0, 6));
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load the overview"));
  }, []);

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Admin</p>
          <h1>Inventory</h1>
          <p className="lede">Publish a flight or bus only after its cities, times, seat layout, and prices are valid. Customers see published schedules only. Confirmed tickets are handled from Bookings before a schedule can change.</p>
        </div>
        <div className="header-actions">
          <Link className="button button-secondary" to="/admin/buses/new">Add bus</Link>
          <Link className="button button-primary" to="/admin/flights/new">Add flight</Link>
        </div>
      </header>
      {error && <p className="banner banner-error">{error}</p>}
      {summary && (
        <section className="stat-grid">
          <article className="stat">
            <span>Draft</span>
            <strong>{summary.by_status.draft}</strong>
          </article>
          <article className="stat">
            <span>Published</span>
            <strong>{summary.by_status.published}</strong>
          </article>
          <article className="stat">
            <span>Cancelled</span>
            <strong>{summary.by_status.cancelled}</strong>
          </article>
          <article className="stat">
            <span>Cities</span>
            <strong>{summary.cities}</strong>
          </article>
        </section>
      )}
      <section className="panel">
        <div className="panel-head">
          <h2>Latest schedules</h2>
          <p className="muted">
            {summary ? `${summary.flights} ${summary.flights === 1 ? "flight" : "flights"} · ${summary.buses} ${summary.buses === 1 ? "bus" : "buses"}` : ""}
          </p>
        </div>
        {schedules.length === 0 ? <p className="empty">No schedules yet. Add a flight or a bus to start the inventory.</p> : null}
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Route</th>
                <th>Service</th>
                <th>Departure</th>
                <th>Seats</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {schedules.map((item) => (
                <tr key={item.id}>
                  <td>
                    <Link to={item.schedule_type === "flight" ? `/admin/flights/${item.id}` : `/admin/buses/${item.id}`}>
                      {routeLabel(item.origin_city.code, item.destination_city.code)}
                    </Link>
                    <div className="muted">{item.origin_city.name} to {item.destination_city.name}</div>
                  </td>
                  <td>{item.schedule_type === "flight" ? item.flight_number : item.operator_name}</td>
                  <td>{formatWhen(item.departure_local)}</td>
                  <td>{describeCapacity(item.capacity)}</td>
                  <td><span className={`pill pill-${item.status}`}>{item.status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
