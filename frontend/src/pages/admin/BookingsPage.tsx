import { useEffect, useState } from "react";
import { api } from "../../api";
import { formatMoney, formatWhen, routeLabel } from "../../format";
import type { AdminBooking } from "../../types";

const FILTERS = [
  ["", "All"],
  ["confirmed", "Confirmed"],
  ["pending_payment", "Paying"],
  ["hold", "Holds"],
  ["cancelled", "Cancelled"],
  ["refunded", "Refunded"],
] as const;

export function BookingsPage() {
  const [rows, setRows] = useState<AdminBooking[]>([]);
  const [status, setStatus] = useState("");
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState("");

  function load(nextStatus = status) {
    setLoading(true);
    const query = nextStatus ? `?status=${encodeURIComponent(nextStatus)}` : "";
    api<AdminBooking[]>(`/api/admin/bookings${query}`)
      .then(setRows)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load bookings"))
      .finally(() => setLoading(false));
  }

  useEffect(() => {
    load("");
  }, []);

  async function sendRefund(row: AdminBooking) {
    setError("");
    setMessage("");
    setSending(row.booking_code);
    try {
      await api(`/api/admin/bookings/${encodeURIComponent(row.booking_code)}/refund`, {
        method: "POST",
        body: JSON.stringify({ amount: amounts[row.booking_code] ?? row.total }),
      });
      setMessage(`Refund sent for ${row.booking_code}.`);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send this refund");
    } finally {
      setSending("");
    }
  }

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Bookings</p>
          <h1>Tickets and refunds</h1>
          <p className="lede">
            Passengers request a refund. You choose the amount and send the money. The seat stays booked until you send it.
          </p>
        </div>
      </header>
      {error && <p className="banner banner-error">{error}</p>}
      {message && <p className="banner banner-ok">{message}</p>}
      <div className="segments" role="tablist" aria-label="Booking status">
        {FILTERS.map(([value, label]) => (
          <button
            key={value || "all"}
            className={status === value ? "segment on" : "segment"}
            type="button"
            onClick={() => {
              setStatus(value);
              load(value);
            }}
          >
            {label}
          </button>
        ))}
      </div>
      {loading ? <p className="muted">Loading bookings…</p> : null}
      {!loading && rows.length === 0 ? <p className="empty">No bookings in this view.</p> : null}
      {!loading && rows.length > 0 && (
        <div className="table-wrap panel">
          <table>
            <thead>
              <tr>
                <th>Booking</th>
                <th>Customer</th>
                <th>Trip</th>
                <th>Seats</th>
                <th>Fare</th>
                <th>Payment</th>
                <th>Refund</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.booking_code}>
                  <td>
                    <strong>{row.booking_code}</strong>
                    <div className="muted">{row.booking_status.replace(/_/g, " ")}</div>
                  </td>
                  <td>
                    {row.customer_name}
                    <div className="muted">{row.customer_email}</div>
                  </td>
                  <td>
                    {routeLabel(row.origin_code, row.destination_code)}
                    <div className="muted">{row.schedule_type} · {formatWhen(row.departure_local)}</div>
                  </td>
                  <td>{row.seats}</td>
                  <td>{formatMoney(row.total)}</td>
                  <td>{row.payment_status}</td>
                  <td>{row.refund_status}</td>
                  <td>
                    {row.booking_status === "confirmed" && (
                      <div className="send-refund">
                        <input
                          aria-label={`Refund amount for ${row.booking_code}`}
                          inputMode="decimal"
                          value={amounts[row.booking_code] ?? row.total}
                          onChange={(event) => setAmounts({ ...amounts, [row.booking_code]: event.target.value })}
                        />
                        <button
                          className="button button-primary button-small"
                          type="button"
                          disabled={sending === row.booking_code}
                          onClick={() => sendRefund(row)}
                        >
                          {row.refund_status === "requested" ? "Send refund" : "Refund"}
                        </button>
                      </div>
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
