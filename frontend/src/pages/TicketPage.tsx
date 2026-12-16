import { useEffect, useState } from "react";
import { useLocation, useParams } from "react-router-dom";
import QRCode from "qrcode";
import { api } from "../api";
import { classLabel, formatMoney, formatWhen, routeLabel } from "../format";
import type { Ticket } from "../types";
import { CustomerShell } from "./CustomerShell";

export function TicketPage() {
  const params = useParams();
  const location = useLocation();
  const code = params.code ?? "";
  const stateTicket = (location.state as { ticket?: Ticket } | null)?.ticket;
  const initialTicket = stateTicket && stateTicket.booking_code === code ? stateTicket : null;
  const [ticket, setTicket] = useState<Ticket | null>(initialTicket);
  const [qr, setQr] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);

  function loadTicket() {
    return api<Ticket>(`/api/tickets/${encodeURIComponent(code)}`).then(setTicket);
  }

  useEffect(() => {
    if (!code) return;
    loadTicket().catch((err: unknown) => {
      if (!initialTicket) {
        setError(err instanceof Error ? err.message : "Could not load this ticket");
      }
    });
  }, [code]);

  useEffect(() => {
    if (!ticket?.qr_token) {
      setQr("");
      return;
    }
    QRCode.toDataURL(ticket.qr_token, { margin: 1, width: 240 })
      .then(setQr)
      .catch(() => setError("Could not draw the ticket QR."));
  }, [ticket]);

  async function requestRefund() {
    if (!ticket) return;
    setBusy(true);
    setError("");
    try {
      await api(`/api/tickets/${encodeURIComponent(ticket.booking_code)}/cancel`, { method: "POST" });
      setConfirming(false);
      await loadTicket();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not request a refund");
    } finally {
      setBusy(false);
    }
  }

  const title = ticket ? `${ticket.trip.origin_city.name} to ${ticket.trip.destination_city.name}` : "Ticket";

  return (
    <CustomerShell title={title}>
      {error && <p className="banner banner-error">{error}</p>}
      {!ticket && !error ? <p className="muted">Loading ticket…</p> : null}
      {ticket && (
        <div className="ticket-layout">
          <section className="panel hold-panel">
            <p className="eyebrow">Booking {ticket.booking_code}</p>
            <p className="route">{routeLabel(ticket.trip.origin_city.code, ticket.trip.destination_city.code)}</p>
            <p className="muted">
              {ticket.trip.schedule_type === "flight"
                ? `${ticket.trip.flight_number} · ${ticket.trip.airline_name}`
                : `${ticket.trip.operator_name} · ${classLabel(ticket.trip.bus_type ?? "")}`}
            </p>
            <p>{formatWhen(ticket.trip.departure_local)}</p>
            <p className="muted">Arrives {formatWhen(ticket.trip.arrival_local)}</p>
            <p>{ticket.seats.map((seat) => `${seat.seat_number} ${classLabel(seat.seat_class)} ${formatMoney(seat.price)}`).join(" · ")}</p>
            <p>Total {formatMoney(ticket.total)}</p>
            {(ticket.guest_name || ticket.guest_email) && (
              <p className="muted">
                {[ticket.guest_name, ticket.guest_email].filter(Boolean).join(" · ")}
              </p>
            )}
            {ticket.boarding_point && <p className="muted">Board at {ticket.boarding_point}. Drop at {ticket.drop_point}.</p>}
            {ticket.status === "confirmed" && (
              <p className="muted">The fare is the price locked when the seats were held. The QR is signed for this booking.</p>
            )}
            {ticket.status === "confirmed" && ticket.refund_status === "none" && (
              <div className="cancel-box">
                <p>Need the money back? Send a request. Fly decides the amount and sends it. This ticket stays valid until then.</p>
                {!confirming && (
                  <button className="button button-ghost" type="button" onClick={() => setConfirming(true)}>
                    Request a refund
                  </button>
                )}
                {confirming && (
                  <div className="header-actions">
                    <button className="button button-danger" type="button" disabled={busy} onClick={requestRefund}>
                      Send request
                    </button>
                    <button className="button button-ghost" type="button" disabled={busy} onClick={() => setConfirming(false)}>
                      Keep ticket
                    </button>
                  </div>
                )}
              </div>
            )}
            {ticket.refund_status === "requested" && <p>Refund requested. Fly will send the money. This ticket is still valid.</p>}
            {ticket.refund_status === "pending" && <p>Fly is sending {formatMoney(ticket.refund_amount)} back.</p>}
            {ticket.status === "refunded" && <p>This ticket was refunded {formatMoney(ticket.refund_amount)}.</p>}
            {ticket.status === "cancelled" && ticket.refund_status === "none" && <p>This ticket is cancelled.</p>}
          </section>
          <aside className="panel qr-frame">
            {ticket.qr_token && qr ? <img src={qr} alt={`QR code for booking ${ticket.booking_code}`} /> : null}
            {ticket.qr_token && !qr ? <p className="muted">Preparing QR…</p> : null}
            {!ticket.qr_token ? <p>This ticket is no longer active.</p> : null}
            <p className="route">{ticket.booking_code}</p>
          </aside>
        </div>
      )}
    </CustomerShell>
  );
}
