import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { classLabel, formatMoney, formatWhen, routeLabel } from "../format";
import type { Ticket } from "../types";
import { CustomerShell } from "./CustomerShell";

export function TicketsPage() {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api<Ticket[]>("/api/tickets")
      .then(setTickets)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load tickets"))
      .finally(() => setLoading(false));
  }, []);

  return (
    <CustomerShell title="Tickets">
      {error && <p className="banner banner-error">{error}</p>}
      {loading ? <p className="muted">Loading tickets…</p> : null}
      {!loading && tickets.length === 0 ? <p className="empty">Tickets show up here after payment.</p> : null}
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
