import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { classLabel, formatMoney, formatWhen, seatsOpen } from "../format";
import type { City, Hold, ScheduleListItem, ScheduleType } from "../types";
import { CustomerShell } from "./CustomerShell";

function lowestFare(prices: Record<string, string>): string {
  const amounts = Object.values(prices)
    .map((price) => Number(price))
    .filter((price) => !Number.isNaN(price));
  if (amounts.length === 0) return "";
  return Math.min(...amounts).toFixed(2);
}

export function CatalogPage() {
  const [cities, setCities] = useState<City[]>([]);
  const [items, setItems] = useState<ScheduleListItem[]>([]);
  const [hold, setHold] = useState<Hold | null>(null);
  const [scheduleType, setScheduleType] = useState<"" | ScheduleType>("");
  const [originId, setOriginId] = useState("");
  const [destinationId, setDestinationId] = useState("");
  const [journeyDate, setJourneyDate] = useState("");
  const [picking, setPicking] = useState<"" | "from" | "to">("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const origin = cities.find((city) => String(city.id) === originId);
  const destination = cities.find((city) => String(city.id) === destinationId);
  const sameCity = originId !== "" && originId === destinationId;

  useEffect(() => {
    api<City[]>("/api/cities")
      .then(setCities)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load cities"));
    api<Hold | null>("/api/holds/current")
      .then(setHold)
      .catch(() => setHold(null));
  }, []);

  useEffect(() => {
    if (sameCity) {
      setItems([]);
      setLoading(false);
      return;
    }
    const params = new URLSearchParams();
    if (scheduleType) params.set("schedule_type", scheduleType);
    if (originId) params.set("origin_city_id", originId);
    if (destinationId) params.set("destination_city_id", destinationId);
    if (journeyDate) params.set("journey_date", journeyDate);
    const query = params.toString();
    setLoading(true);
    api<ScheduleListItem[]>(`/api/schedules/published${query ? `?${query}` : ""}`)
      .then(setItems)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load schedules"))
      .finally(() => setLoading(false));
  }, [scheduleType, originId, destinationId, journeyDate, sameCity]);

  return (
    <CustomerShell title="Where to?">
      <p className="lede">Hold a seat for 10 minutes. Flight numbers here are labels on services this business sells.</p>
      {hold && (
        <Link className="banner banner-hold" to={`/app/trips/${hold.trip.id}`}>
          {hold.status === "pending_payment" ? "Payment in progress" : "Seats held"} · {hold.trip.origin_city.code} to{" "}
          {hold.trip.destination_city.code}
        </Link>
      )}
      {error && <p className="banner banner-error">{error}</p>}
      <section className="search-panel">
        <div className="segments" role="tablist" aria-label="Service">
          {(
            [
              ["", "All"],
              ["flight", "Flights"],
              ["bus", "Buses"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={label}
              className={scheduleType === value ? "segment on" : "segment"}
              type="button"
              onClick={() => setScheduleType(value)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="route-pick">
          <button className="place" type="button" onClick={() => setPicking(picking === "from" ? "" : "from")}>
            <span>From</span>
            <strong>{origin ? origin.code : "Anywhere"}</strong>
            <em>{origin ? origin.name : "Any city"}</em>
          </button>
          <button className="place" type="button" onClick={() => setPicking(picking === "to" ? "" : "to")}>
            <span>To</span>
            <strong>{destination ? destination.code : "Anywhere"}</strong>
            <em>{destination ? destination.name : "Any city"}</em>
          </button>
        </div>
        <label className="date-field">
          Date
          <input type="date" value={journeyDate} onChange={(event) => setJourneyDate(event.target.value)} />
        </label>
        {picking && (
          <div className="city-menu">
            <button
              type="button"
              className={!(picking === "from" ? originId : destinationId) ? "on" : ""}
              onClick={() => {
                if (picking === "from") setOriginId("");
                else setDestinationId("");
                setPicking("");
              }}
            >
              Anywhere
            </button>
            {cities.map((city) => {
              const selected = String(city.id) === (picking === "from" ? originId : destinationId);
              return (
                <button
                  key={city.id}
                  type="button"
                  className={selected ? "on" : ""}
                  onClick={() => {
                    if (picking === "from") setOriginId(String(city.id));
                    else setDestinationId(String(city.id));
                    setPicking("");
                  }}
                >
                  <strong>{city.code}</strong>
                  {city.name}
                </button>
              );
            })}
          </div>
        )}
      </section>
      {sameCity ? <p className="empty">Choose two different cities.</p> : null}
      {loading ? <p className="muted">Loading published schedules…</p> : null}
      {!loading && !sameCity && items.length === 0 ? <p className="empty">No published schedules match this search.</p> : null}
      <div className="card-list">
        {items.map((item) => (
          <Link className="flight-card" key={item.id} to={`/app/trips/${item.id}`}>
            <div>
              <p className="when">{formatWhen(item.departure_local)}</p>
              <p className="route-line">
                <strong>{item.origin_city.code}</strong>
                <span />
                <strong>{item.destination_city.code}</strong>
              </p>
              <p className="muted">Arrives {formatWhen(item.arrival_local)}</p>
            </div>
            <div>
              <p>
                {item.schedule_type === "flight"
                  ? `${item.airline_name} · ${item.flight_number}`
                  : `${item.operator_name} · ${classLabel(item.bus_type ?? "")}`}
              </p>
              <p className="muted">{item.seats_available != null ? seatsOpen(item.seats_available) : "Seats on the trip"}</p>
            </div>
            <div className="fare-block">
              <strong>{formatMoney(lowestFare(item.prices))}</strong>
              <span>from</span>
            </div>
          </Link>
        ))}
      </div>
    </CustomerShell>
  );
}
