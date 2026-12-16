import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import { classLabel, formatMoney, formatWhen, routeLabel } from "../format";
import type { Ticket } from "../types";
import { CustomerShell } from "./CustomerShell";

export function TicketsPage() {
  const navigate = useNavigate();
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [lookupCode, setLookupCode] = useState("");
  const [lookupEmail, setLookupEmail] = useState("");
  const [lookupError, setLookupError] = useState("");
  const [searching, setSearching] = useState(false);

  useEffect(() => {
    api<Ticket[]>("/api/tickets")
      .then(setTickets)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load tickets"))
      .finally(() => setLoading(false));
  }, []);

  async function findTicket(event: FormEvent) {
    event.preventDefault();
    const code = lookupCode.trim().toUpperCase();
    if (!code) return;
    setSearching(true);
    setLookupError("");
    try {
      const params = new URLSearchParams({ booking_code: code });
      if (lookupEmail.trim()) params.set("email", lookupEmail.trim());
      const found = await api<Ticket>(`/api/tickets/lookup?${params.toString()}`);
      navigate(`/app/tickets/${encodeURIComponent(found.booking_code)}`, { state: { ticket: found } });
    } catch (err: unknown) {
      setLookupError(err instanceof Error ? err.message : "Ticket not found");
    } finally {
      setSearching(false);
    }
  }

  return (
    <CustomerShell title="Tickets">
      <form className="panel policy-form" onSubmit={findTicket}>
        <h2>Find a booking</h2>
        <p className="muted">Enter your booking code (and email if you added one) to view a ticket from any browser.</p>
        {lookupError && <p className="banner banner-error">{lookupError}</p>}
        <div className="field-grid">
          <label>
            Booking code
            <input
              placeholder="FY..."
              value={lookupCode}
              onChange={(event) => setLookupCode(event.target.value)}
              required
            />
          </label>
          <label>
            Email (if provided)
            <input
              type="email"
              placeholder="you@example.com"
              value={lookupEmail}
              onChange={(event) => setLookupEmail(event.target.value)}
            />
          </label>
        </div>
        <div className="form-actions">
          <button className="button button-secondary" type="submit" disabled={searching}>
            {searching ? "Looking up…" : "Find ticket"}
          </button>
        </div>
      </form>
      {error && <p className="banner banner-error">{error}</p>}
      {loading ? <p className="muted">Loading tickets…</p> : null}
      {!loading && tickets.length === 0 ? <p className="empty">Tickets booked in this browser show up here after payment.</p> : null}
      <div className="card-list">
        {tickets.map((ticket) => (
          <Link className="result-card" key={ticket.booking_code} to={`/app/tickets/${ticket.booking_code}`}>
            <div>
              <p className="route">{ticket.booking_code}</p>
              <h2>
                {ticket.trip.origin_city.name} to {ticket.trip.destination_city.name}
              </h2>
              <p className="muted">{routeLabel(ticket.trip.origin_city.code, ticket.trip.destination_city.code)}</p>
            </div>
            <div>
              <p>{formatWhen(ticket.trip.departure_local)}</p>
              <p className="muted">{ticket.seats.map((seat) => `${seat.seat_number} ${classLabel(seat.seat_class)}`).join(" · ")}</p>
            </div>
            <div>
              <p>{formatMoney(ticket.total)}</p>
              <p className="muted">{ticket.status}</p>
            </div>
          </Link>
        ))}
      </div>
    </CustomerShell>
  );
}
