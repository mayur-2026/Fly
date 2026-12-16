import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import { useAuth } from "../auth";
import { classLabel, describePrices, formatMoney, formatRemaining, formatWhen, routeLabel } from "../format";
import type { Checkout, Hold, PaymentResult, ScheduleDetail, SeatMap, SeatState } from "../types";
import { CustomerShell } from "./CustomerShell";

const MAX_SEATS = 6;

export function TripPage() {
  const { user } = useAuth();
  const params = useParams();
  const navigate = useNavigate();
  const scheduleId = Number(params.id);
  const [schedule, setSchedule] = useState<ScheduleDetail | null>(null);
  const [seatMap, setSeatMap] = useState<SeatMap | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const [boarding, setBoarding] = useState("");
  const [drop, setDrop] = useState("");
  const [guestName, setGuestName] = useState("");
  const [guestEmail, setGuestEmail] = useState("");
  const [cardNumber, setCardNumber] = useState("");
  const [cardExpiry, setCardExpiry] = useState("");
  const [cardCvc, setCardCvc] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false);
  const [confirmRelease, setConfirmRelease] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const [reloadToken, setReloadToken] = useState(0);
  const heldBefore = useRef(false);
  const firedExpiry = useRef<number | null>(null);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (!Number.isInteger(scheduleId)) {
      setError("This departure does not exist.");
      return;
    }
    let stop = false;
    async function load() {
      try {
        const [detail, seats] = await Promise.all([
          api<ScheduleDetail>(`/api/schedules/${scheduleId}`),
          api<SeatMap>(`/api/schedules/${scheduleId}/seats`),
        ]);
        if (stop) return;
        setSchedule(detail);
        setSeatMap(seats);
      } catch (err: unknown) {
        if (stop) return;
        setError(err instanceof Error ? err.message : "Could not load this departure");
      }
    }
    void load();
    const poll = window.setInterval(() => void load(), 10000);
    return () => {
      stop = true;
      window.clearInterval(poll);
    };
  }, [scheduleId, reloadToken]);

  const ownHold: Hold | null =
    seatMap?.your_hold &&
    (seatMap.your_hold.status === "hold" || seatMap.your_hold.status === "pending_payment") &&
    seatMap.your_hold.trip.id === scheduleId
      ? seatMap.your_hold
      : null;
  const otherHold = seatMap?.your_hold && seatMap.your_hold.trip.id !== scheduleId ? seatMap.your_hold : null;

  useEffect(() => {
    if (ownHold) {
      heldBefore.current = true;
      return;
    }
    if (heldBefore.current) {
      heldBefore.current = false;
      setSelected([]);
      setConfirmRelease(false);
      setNotice("The hold ended. These seats are open again.");
    }
  }, [ownHold]);

  useEffect(() => {
    if (!ownHold) {
      firedExpiry.current = null;
      return;
    }
    if (new Date(ownHold.expires_at).getTime() > now) return;
    if (firedExpiry.current === ownHold.id) return;
    firedExpiry.current = ownHold.id;
    setReloadToken((value) => value + 1);
  }, [now, ownHold]);

  useEffect(() => {
    if (!seatMap) return;
    const open = new Set(seatMap.seats.filter((seat) => seat.state === "available").map((seat) => seat.id));
    setSelected((current) => current.filter((id) => open.has(id)));
  }, [seatMap]);

  useEffect(() => {
    if (!schedule || schedule.schedule_type !== "bus") return;
    if (schedule.boarding_points.length === 1) setBoarding(schedule.boarding_points[0].name);
    if (schedule.drop_points.length === 1) setDrop(schedule.drop_points[0].name);
  }, [schedule]);

  const rows = useMemo(() => {
    const grouped = new Map<number, SeatState[]>();
    for (const seat of seatMap?.seats ?? []) {
      const row = grouped.get(seat.row_number) ?? [];
      row.push(seat);
      grouped.set(seat.row_number, row);
    }
    return [...grouped.entries()].sort((left, right) => left[0] - right[0]);
  }, [seatMap]);

  const selectedSeats = (seatMap?.seats ?? []).filter((seat) => selected.includes(seat.id));
  const total = selectedSeats.reduce((sum, seat) => sum + Number(seat.price), 0);

  function toggle(seat: SeatState) {
    if (ownHold || otherHold) return;
    setNotice("");
    if (selected.includes(seat.id)) {
      setSelected(selected.filter((id) => id !== seat.id));
      return;
    }
    if (seat.state !== "available") return;
    if (selected.length >= MAX_SEATS) {
      setError(`You can hold up to ${MAX_SEATS} seats.`);
      return;
    }
    setError("");
    setSelected([...selected, seat.id]);
  }

  async function holdSeats() {
    if (!schedule) return;
    setError("");
    setNotice("");
    if (schedule.schedule_type === "bus" && (!boarding || !drop)) {
      setError("Choose a boarding point and a drop point.");
      return;
    }
    setPending(true);
    try {
      const created = await api<Hold>("/api/holds", {
        method: "POST",
        body: JSON.stringify({
          schedule_id: schedule.id,
          seat_ids: selected,
          boarding_point: schedule.schedule_type === "bus" ? boarding : null,
          drop_point: schedule.schedule_type === "bus" ? drop : null,
        }),
      });
      const heldIds = new Set(created.seats.map((seat) => seat.seat_id).filter((id): id is number => id !== null));
      setSeatMap((current) =>
        current
          ? {
              ...current,
              your_hold: created,
              seats: current.seats.map((seat) => (heldIds.has(seat.id) ? { ...seat, state: "yours" } : seat)),
            }
          : current,
      );
      setSelected([]);
      setNotice("These seats are held for you.");
      setReloadToken((value) => value + 1);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Could not hold these seats");
      setReloadToken((value) => value + 1);
    } finally {
      setPending(false);
    }
  }

  async function pay() {
    if (!ownHold) return;
    setPending(true);
    setError("");
    try {
      const checkout = await api<Checkout>("/api/payments", {
        method: "POST",
        body: JSON.stringify({
          booking_id: ownHold.id,
          ...(user
            ? {}
            : {
                guest_name: guestName.trim() || null,
                guest_email: guestEmail.trim() || null,
              }),
        }),
      });
      const digits = cardNumber.replace(/\D/g, "");
      if (digits.length >= 12) {
        const expMatch = cardExpiry.trim().match(/^(\d{1,2})\s*[/\-]\s*(\d{2,4})$/);
        const expMonth = expMatch ? Number(expMatch[1]) : 12;
        const rawYear = expMatch ? Number(expMatch[2]) : 2028;
        const expYear = rawYear < 100 ? 2000 + rawYear : rawYear;
        const result = await api<PaymentResult>(`/api/payments/${checkout.provider_ref}/card`, {
          method: "POST",
          body: JSON.stringify({
            card_number: digits,
            exp_month: expMonth,
            exp_year: expYear,
            cvc: cardCvc.trim() || "424",
          }),
        });
        if (!result.ticket) {
          setError("The payment was not confirmed.");
          setReloadToken((value) => value + 1);
          return;
        }
        navigate(`/app/tickets/${result.ticket.booking_code}`, { state: { ticket: result.ticket } });
        return;
      }
      if (checkout.checkout_url) {
        window.location.assign(checkout.checkout_url);
        return;
      }
      const result = await api<PaymentResult>(`/api/payments/${checkout.provider_ref}/demo`, { method: "POST" });
      if (!result.ticket) {
        setError("The payment was not confirmed.");
        setReloadToken((value) => value + 1);
        return;
      }
      navigate(`/app/tickets/${result.ticket.booking_code}`, { state: { ticket: result.ticket } });
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Payment was not confirmed");
      setReloadToken((value) => value + 1);
    } finally {
      setPending(false);
    }
  }

  async function releaseHold() {
    if (!ownHold) return;
    setPending(true);
    setError("");
    try {
      heldBefore.current = false;
      await api(`/api/holds/${ownHold.id}`, { method: "DELETE" });
      setConfirmRelease(false);
      setNotice("The hold is released. These seats are open again.");
      setReloadToken((value) => value + 1);
    } catch (err: unknown) {
      heldBefore.current = true;
      setError(err instanceof Error ? err.message : "Could not release the hold");
    } finally {
      setPending(false);
    }
  }

  const title = schedule
    ? `${schedule.origin_city.name} to ${schedule.destination_city.name}`
    : "Departure";

  return (
    <CustomerShell title={title}>
      {error && <p className="banner banner-error">{error}</p>}
      {notice && <p className="banner banner-ok">{notice}</p>}
      {otherHold && (
        <p className="banner banner-hold">
          You already have a hold on {otherHold.trip.origin_city.name} to {otherHold.trip.destination_city.name}.{" "}
          <Link to={`/app/trips/${otherHold.trip.id}`}>Open that hold</Link> before choosing seats here.
        </p>
      )}
      {!schedule || !seatMap ? (error ? null : <p className="muted">Loading this departure…</p>) : (
        <div className="trip">
          <section className="panel hold-panel">
            <p className="route">{routeLabel(schedule.origin_city.code, schedule.destination_city.code)}</p>
            <p className="muted">
              {schedule.schedule_type === "flight"
                ? `${schedule.flight_number} · ${schedule.airline_name}`
                : `${schedule.operator_name} · ${classLabel(schedule.bus_type ?? "")}`}
            </p>
            <p>{formatWhen(schedule.departure_local)}</p>
            <p className="muted">Arrives {formatWhen(schedule.arrival_local)}</p>
            <p>{describePrices(schedule.prices)}</p>
            {schedule.schedule_type === "bus" && (
              <div className="stop-picks">
                <div>
                  <p className="muted">Boarding</p>
                  <div className="chip-row">
                    {schedule.boarding_points.map((point) => (
                      <button
                        key={point.name}
                        className={boarding === point.name ? "chip on" : "chip"}
                        type="button"
                        disabled={Boolean(ownHold) || pending}
                        onClick={() => setBoarding(point.name)}
                      >
                        {point.name}
                        {point.time_local ? ` · ${point.time_local}` : ""}
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <p className="muted">Drop</p>
                  <div className="chip-row">
                    {schedule.drop_points.map((point) => (
                      <button
                        key={point.name}
                        className={drop === point.name ? "chip on" : "chip"}
                        type="button"
                        disabled={Boolean(ownHold) || pending}
                        onClick={() => setDrop(point.name)}
                      >
                        {point.name}
                        {point.time_local ? ` · ${point.time_local}` : ""}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )}
            {ownHold ? (
              <div className="hold-panel">
                <p className="eyebrow">Hold {ownHold.booking_code}</p>
                <p className="countdown" aria-label="Time remaining on this hold">
                  {formatRemaining(ownHold.expires_at, now)}
                </p>
                <p>These seats are held for you. The fare was locked when the hold started.</p>
                <p>
                  {ownHold.seats.map((seat) => `${seat.seat_number} ${classLabel(seat.seat_class)}`).join(" · ")}
                </p>
                <p>Total {formatMoney(ownHold.total)}</p>
                {ownHold.boarding_point && <p className="muted">Board at {ownHold.boarding_point}. Drop at {ownHold.drop_point}.</p>}
                {!user && ownHold.status === "hold" && (
                  <div className="field-grid">
                    <label>
                      Passenger name (optional)
                      <input
                        type="text"
                        placeholder="Full name"
                        value={guestName}
                        onChange={(event) => setGuestName(event.target.value)}
                      />
                    </label>
                    <label>
                      Email (optional)
                      <input
                        type="email"
                        placeholder="you@example.com"
                        value={guestEmail}
                        onChange={(event) => setGuestEmail(event.target.value)}
                      />
                    </label>
                  </div>
                )}
                <div className="field-grid">
                  <label>
                    Card number
                    <input
                      type="text"
                      name="cardNumber"
                      autoComplete="cc-number"
                      placeholder="4242 4242 4242 4242"
                      value={cardNumber}
                      onChange={(event) => setCardNumber(event.target.value)}
                    />
                  </label>
                  <label>
                    Expiry (MM/YY)
                    <input
                      type="text"
                      name="cardExpiry"
                      autoComplete="cc-exp"
                      placeholder="12/28"
                      value={cardExpiry}
                      onChange={(event) => setCardExpiry(event.target.value)}
                    />
                  </label>
                  <label>
                    CVC
                    <input
                      type="text"
                      name="cardCvc"
                      autoComplete="cc-csc"
                      placeholder="424"
                      value={cardCvc}
                      onChange={(event) => setCardCvc(event.target.value)}
                    />
                  </label>
                </div>
                <button className="button button-primary" type="button" disabled={pending} onClick={() => void pay()}>
                  Pay {formatMoney(ownHold.total)}
                </button>
                {confirmRelease ? (
                  <div className="confirm-box">
                    <p>Release this hold? The seats go back on sale.</p>
                    <div className="form-actions">
                      <button className="button button-danger" type="button" disabled={pending} onClick={() => void releaseHold()}>
                        Release hold
                      </button>
                      <button className="button button-ghost" type="button" onClick={() => setConfirmRelease(false)}>
                        Keep the hold
                      </button>
                    </div>
                  </div>
                ) : (
                  <button className="button button-secondary" type="button" onClick={() => setConfirmRelease(true)}>
                    Release hold
                  </button>
                )}
              </div>
            ) : (
              <div className="hold-panel">
                <p className="muted">Select up to {MAX_SEATS} seats. A hold lasts 10 minutes.</p>
                {selectedSeats.length > 0 && (
                  <p>
                    {selectedSeats.map((seat) => seat.seat_number).join(", ")} · {formatMoney(total.toFixed(2))}
                  </p>
                )}
                <button
                  className="button button-primary"
                  type="button"
                  disabled={pending || selected.length === 0 || Boolean(otherHold)}
                  onClick={() => void holdSeats()}
                >
                  Hold seats
                </button>
              </div>
            )}
          </section>
          <aside className="panel seat-panel">
            <h2>Seats</h2>
            <div className="legend">
              <span><i className="swatch swatch-available" /> Open</span>
              <span><i className="swatch swatch-selected" /> Selected</span>
              <span><i className="swatch swatch-yours" /> Your hold</span>
              <span><i className="swatch swatch-held" /> Held</span>
              <span><i className="swatch swatch-booked" /> Booked</span>
            </div>
            <div className="seat-map" role="group" aria-label="Seat map">
              {rows.map(([row, seats]) => (
                <div className="seat-row" key={row}>
                  <span className="row-index">{row}</span>
                  {seats.map((seat) => {
                    const isSelected = selected.includes(seat.id);
                    const state = isSelected ? "selected" : seat.state;
                    const disabled = pending || Boolean(ownHold) || Boolean(otherHold) || (seat.state !== "available" && !isSelected);
                    return (
                      <button
                        key={seat.id}
                        type="button"
                        className={`seat seat-button seat-${state}`}
                        aria-pressed={isSelected}
                        aria-label={`${seat.seat_number} ${classLabel(seat.seat_class)} ${formatMoney(seat.price)} ${state}`}
                        disabled={disabled}
                        onClick={() => toggle(seat)}
                      >
                        {seat.seat_number}
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
          </aside>
        </div>
      )}
    </CustomerShell>
  );
}
