import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../../api";
import { classLabel } from "../../format";
import type {
  BusType,
  City,
  ScheduleDetail,
  ScheduleFormState,
  ScheduleType,
  SectionInput,
  StopInput,
} from "../../types";

const emptyStop = (): StopInput => ({ name: "", time_local: "" });

function sectionsForBus(busType: BusType, rows: number): SectionInput[] {
  if (busType === "seater") return [{ seat_class: "seater", from_row: "1", to_row: String(rows) }];
  if (busType === "sleeper") return [{ seat_class: "sleeper", from_row: "1", to_row: String(rows) }];
  const midpoint = Math.max(1, Math.floor(rows / 2));
  return [
    { seat_class: "seater", from_row: "1", to_row: String(midpoint) },
    { seat_class: "sleeper", from_row: String(Math.min(rows, midpoint + 1)), to_row: String(rows) },
  ];
}

function blankForm(kind: ScheduleType): ScheduleFormState {
  const rows = kind === "flight" ? 12 : 8;
  return {
    origin_city_id: "",
    destination_city_id: "",
    departure_local: "",
    arrival_local: "",
    flight_number: "",
    airline_name: "",
    operator_name: "",
    bus_type: "seater_sleeper",
    boarding_points: [emptyStop()],
    drop_points: [emptyStop()],
    prices: { economy: "", business: "", seater: "", sleeper: "" },
    rows: String(rows),
    columns: kind === "flight" ? "A B C D E F" : "A B C D",
    sections:
      kind === "flight"
        ? [
            { seat_class: "business", from_row: "1", to_row: "2" },
            { seat_class: "economy", from_row: "3", to_row: String(rows) },
          ]
        : sectionsForBus("seater_sleeper", rows),
  };
}

function formFromSchedule(schedule: ScheduleDetail): ScheduleFormState {
  const prices = { economy: "", business: "", seater: "", sleeper: "", ...schedule.prices };
  return {
    origin_city_id: String(schedule.origin_city.id),
    destination_city_id: String(schedule.destination_city.id),
    departure_local: schedule.departure_local.slice(0, 16),
    arrival_local: schedule.arrival_local.slice(0, 16),
    flight_number: schedule.flight_number ?? "",
    airline_name: schedule.airline_name ?? "",
    operator_name: schedule.operator_name ?? "",
    bus_type: schedule.bus_type ?? "seater",
    boarding_points: schedule.boarding_points.length
      ? schedule.boarding_points.map((point) => ({ name: point.name, time_local: point.time_local ?? "" }))
      : [emptyStop()],
    drop_points: schedule.drop_points.length
      ? schedule.drop_points.map((point) => ({ name: point.name, time_local: point.time_local ?? "" }))
      : [emptyStop()],
    prices,
    rows: String(schedule.layout.rows),
    columns: schedule.layout.columns.join(" "),
    sections: schedule.layout.sections.map((section) => ({
      seat_class: section.seat_class,
      from_row: String(section.from_row),
      to_row: String(section.to_row),
    })),
  };
}

function activeSections(form: ScheduleFormState): SectionInput[] {
  return form.sections.filter((section) => section.from_row.trim() && section.to_row.trim());
}

function previewError(form: ScheduleFormState): string | null {
  const rows = Number(form.rows);
  const columns = form.columns.split(/[\s,]+/).filter(Boolean);
  if (!Number.isInteger(rows) || rows < 1 || rows > 60) return "Rows must be between 1 and 60";
  if (columns.length === 0) return "Enter seat columns, such as A B C D";
  const covered = new Array<boolean>(rows + 1).fill(false);
  for (const section of activeSections(form)) {
    const from = Number(section.from_row);
    const to = Number(section.to_row);
    if (!Number.isInteger(from) || !Number.isInteger(to) || from < 1 || to > rows || from > to) {
      return "Each seat section must sit inside the row range";
    }
    for (let row = from; row <= to; row += 1) {
      if (covered[row]) return `Row ${row} is assigned to more than one seat class`;
      covered[row] = true;
    }
  }
  const missing = covered.map((used, row) => (row > 0 && !used ? row : 0)).filter(Boolean);
  if (missing.length) return `Assign every row to a seat class. Missing rows: ${missing.slice(0, 8).join(", ")}`;
  return null;
}

function rowClass(form: ScheduleFormState, row: number): string {
  for (const section of activeSections(form)) {
    const from = Number(section.from_row);
    const to = Number(section.to_row);
    if (row >= from && row <= to) return section.seat_class;
  }
  return "";
}

export function ScheduleFormPage({ kind }: { kind: ScheduleType }) {
  const params = useParams();
  const scheduleId = params.id ? Number(params.id) : null;
  const navigate = useNavigate();
  const [cities, setCities] = useState<City[]>([]);
  const [form, setForm] = useState<ScheduleFormState>(() => blankForm(kind));
  const [status, setStatus] = useState<ScheduleDetail["status"] | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [loaded, setLoaded] = useState(scheduleId === null);
  const title = kind === "flight" ? "flight" : "bus";

  useEffect(() => {
    api<City[]>("/api/cities")
      .then(setCities)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load cities"));
  }, []);

  useEffect(() => {
    const savedNotice = sessionStorage.getItem("fly_form_notice");
    const savedError = sessionStorage.getItem("fly_form_error");
    if (savedNotice) {
      sessionStorage.removeItem("fly_form_notice");
      setNotice(savedNotice);
    }
    if (savedError) {
      sessionStorage.removeItem("fly_form_error");
      setError(savedError);
    }
    if (!scheduleId) {
      setLoaded(true);
      return;
    }
    setLoaded(false);
    setPending(false);
    api<ScheduleDetail>(`/api/schedules/${scheduleId}`)
      .then((schedule) => {
        setForm(formFromSchedule(schedule));
        setStatus(schedule.status);
        setLoaded(true);
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load this schedule"));
  }, [scheduleId]);

  const columns = form.columns.split(/[\s,]+/).filter(Boolean).map((column) => column.toUpperCase());
  const rows = Number(form.rows) || 0;
  const layoutError = useMemo(() => previewError(form), [form]);
  const counts = useMemo(() => {
    const tally: Record<string, number> = {};
    if (layoutError || rows < 1) return tally;
    for (let row = 1; row <= rows; row += 1) {
      const seatClass = rowClass(form, row);
      if (!seatClass) continue;
      tally[seatClass] = (tally[seatClass] ?? 0) + columns.length;
    }
    return tally;
  }, [columns.length, form, layoutError, rows]);

  function patch(partial: Partial<ScheduleFormState>) {
    setForm((current) => ({ ...current, ...partial }));
  }

  function updateSection(seatClass: string, field: "from_row" | "to_row", value: string) {
    setForm((current) => {
      const exists = current.sections.some((section) => section.seat_class === seatClass);
      const sections = exists
        ? current.sections.map((section) => (section.seat_class === seatClass ? { ...section, [field]: value } : section))
        : [...current.sections, { seat_class: seatClass, from_row: "", to_row: "", [field]: value }];
      return { ...current, sections };
    });
  }

  function sectionValue(seatClass: string, field: "from_row" | "to_row"): string {
    return form.sections.find((section) => section.seat_class === seatClass)?.[field] ?? "";
  }

  function updateStop(key: "boarding_points" | "drop_points", index: number, field: keyof StopInput, value: string) {
    setForm((current) => ({
      ...current,
      [key]: current[key].map((point, pointIndex) => (pointIndex === index ? { ...point, [field]: value } : point)),
    }));
  }

  function buildPayload(): Record<string, unknown> {
    if (!form.origin_city_id || !form.destination_city_id) throw new Error("Choose a departure city and a destination city");
    if (form.origin_city_id === form.destination_city_id) throw new Error("Departure and destination must be different cities");
    if (!form.departure_local || !form.arrival_local) throw new Error("Enter the departure and arrival");
    const problem = previewError(form);
    if (problem) throw new Error(problem);
    const sections = activeSections(form).map((section) => ({
      seat_class: section.seat_class,
      from_row: Number(section.from_row),
      to_row: Number(section.to_row),
    }));
    const used = new Set(sections.map((section) => section.seat_class));
    const prices: Record<string, string> = {};
    for (const seatClass of used) {
      const amount = form.prices[seatClass]?.trim();
      if (!amount) throw new Error(`Set a price for ${classLabel(seatClass).toLowerCase()}`);
      prices[seatClass] = amount;
    }
    const shared = {
      schedule_type: kind,
      origin_city_id: Number(form.origin_city_id),
      destination_city_id: Number(form.destination_city_id),
      departure_local: form.departure_local,
      arrival_local: form.arrival_local,
      prices,
      layout: { rows: Number(form.rows), columns, sections },
    };
    if (kind === "flight") {
      if (!form.flight_number.trim()) throw new Error("Enter a flight number");
      if (!form.airline_name.trim()) throw new Error("Enter an airline name");
      return { ...shared, flight_number: form.flight_number, airline_name: form.airline_name };
    }
    const boarding = form.boarding_points.filter((point) => point.name.trim());
    const drops = form.drop_points.filter((point) => point.name.trim());
    if (!form.operator_name.trim()) throw new Error("Enter a bus operator");
    if (boarding.length === 0) throw new Error("Add at least one boarding point");
    if (drops.length === 0) throw new Error("Add at least one drop point");
    return {
      ...shared,
      operator_name: form.operator_name,
      bus_type: form.bus_type,
      boarding_points: boarding.map((point) => ({ name: point.name.trim(), time_local: point.time_local || null })),
      drop_points: drops.map((point) => ({ name: point.name.trim(), time_local: point.time_local || null })),
    };
  }

  async function save(publish: boolean) {
    setPending(true);
    setError("");
    setNotice("");
    let saved: ScheduleDetail;
    try {
      const payload = buildPayload();
      saved = scheduleId
        ? await api<ScheduleDetail>(`/api/schedules/${scheduleId}`, { method: "PUT", body: JSON.stringify(payload) })
        : await api<ScheduleDetail>("/api/schedules", { method: "POST", body: JSON.stringify(payload) });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the schedule");
      setPending(false);
      return;
    }

    if (publish) {
      try {
        saved = await api<ScheduleDetail>(`/api/schedules/${saved.id}/publish`, { method: "POST" });
      } catch (err) {
        const message = err instanceof Error ? err.message : "The draft was saved, but it could not be published";
        if (!scheduleId) {
          sessionStorage.setItem("fly_form_error", message);
          setPending(false);
          navigate(`/admin/${kind}s/${saved.id}`, { replace: true });
          return;
        }
        setStatus(saved.status);
        setForm(formFromSchedule(saved));
        setError(message);
        setPending(false);
        return;
      }
    }

    const message = saved.status === "published" ? "Schedule published. Customers can see it now." : "Draft saved.";
    if (!scheduleId) {
      sessionStorage.setItem("fly_form_notice", message);
      setPending(false);
      navigate(`/admin/${kind}s/${saved.id}`, { replace: true });
      return;
    }
    setStatus(saved.status);
    setForm(formFromSchedule(saved));
    setNotice(message);
    setPending(false);
  }

  async function cancelSchedule() {
    if (!scheduleId) return;
    setPending(true);
    setError("");
    try {
      const cancelled = await api<ScheduleDetail>(`/api/schedules/${scheduleId}/cancel`, { method: "POST" });
      setStatus(cancelled.status);
      setConfirmCancel(false);
      setNotice("Schedule cancelled. Customers will no longer see it.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not cancel the schedule");
    } finally {
      setPending(false);
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void save(false);
  }

  if (!loaded) {
    return (
      <div className="page">
        <p className="muted">Loading schedule…</p>
      </div>
    );
  }

  const priceClasses = kind === "flight" ? ["economy", "business"] : form.bus_type === "seater" ? ["seater"] : form.bus_type === "sleeper" ? ["sleeper"] : ["seater", "sleeper"];
  const sectionClasses = priceClasses;

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow"><Link to={`/admin/${kind}s`}>{kind === "flight" ? "Flights" : "Buses"}</Link></p>
          <h1>{scheduleId ? `Edit ${title}` : `Add ${title}`}</h1>
          <p className="lede">
            {kind === "flight"
              ? "This flight is inventory your business operates or is authorized to sell. Publishing it does not issue an airline ticket."
              : "Set the operator, boarding points, drop points, and whether seats are seater, sleeper, or both."}
          </p>
        </div>
        {status && <span className={`pill pill-${status}`}>{status}</span>}
      </header>
      {error && <p className="banner banner-error">{error}</p>}
      {notice && <p className="banner banner-ok">{notice}</p>}
      <form className="editor" onSubmit={onSubmit}>
        <div className="editor-main panel">
          <div className="field-grid">
            <label>
              Departure city
              <select value={form.origin_city_id} onChange={(event) => patch({ origin_city_id: event.target.value })} required>
                <option value="">Select city</option>
                {cities.map((city) => <option key={city.id} value={city.id}>{city.name} ({city.code})</option>)}
              </select>
            </label>
            <label>
              Destination city
              <select value={form.destination_city_id} onChange={(event) => patch({ destination_city_id: event.target.value })} required>
                <option value="">Select city</option>
                {cities.map((city) => <option key={city.id} value={city.id}>{city.name} ({city.code})</option>)}
              </select>
            </label>
            <label>
              Departure
              <input type="datetime-local" value={form.departure_local} onChange={(event) => patch({ departure_local: event.target.value })} required />
            </label>
            <label>
              Arrival
              <input type="datetime-local" value={form.arrival_local} onChange={(event) => patch({ arrival_local: event.target.value })} required />
            </label>
            {kind === "flight" ? (
              <>
                <label>
                  Flight number
                  <input value={form.flight_number} onChange={(event) => patch({ flight_number: event.target.value })} placeholder="FL102" required />
                </label>
                <label>
                  Airline name
                  <input value={form.airline_name} onChange={(event) => patch({ airline_name: event.target.value })} placeholder="Fly Express" required />
                </label>
              </>
            ) : (
              <>
                <label>
                  Operator
                  <input value={form.operator_name} onChange={(event) => patch({ operator_name: event.target.value })} required />
                </label>
                <label>
                  Bus type
                  <select
                    value={form.bus_type}
                    onChange={(event) => {
                      const busType = event.target.value as BusType;
                      patch({ bus_type: busType, sections: sectionsForBus(busType, Number(form.rows) || 8) });
                    }}
                  >
                    <option value="seater">Seater</option>
                    <option value="sleeper">Sleeper</option>
                    <option value="seater_sleeper">Seater and sleeper</option>
                  </select>
                </label>
              </>
            )}
          </div>

          {kind === "bus" && (
            <div className="stop-grid">
              <StopEditor
                label="Boarding points"
                points={form.boarding_points}
                onChange={(boarding_points) => patch({ boarding_points })}
                onPoint={(index, field, value) => updateStop("boarding_points", index, field, value)}
              />
              <StopEditor
                label="Drop points"
                points={form.drop_points}
                onChange={(drop_points) => patch({ drop_points })}
                onPoint={(index, field, value) => updateStop("drop_points", index, field, value)}
              />
            </div>
          )}

          <h2>Seat layout</h2>
          <div className="field-grid">
            <label>
              Rows
              <input type="number" min={1} max={60} value={form.rows} onChange={(event) => patch({ rows: event.target.value })} required />
            </label>
            <label>
              Columns
              <input value={form.columns} onChange={(event) => patch({ columns: event.target.value })} required />
            </label>
            {sectionClasses.map((seatClass) => (
              <div className="section-pair" key={seatClass}>
                <label>
                  {classLabel(seatClass)} from row
                  <input type="number" min={1} value={sectionValue(seatClass, "from_row")} onChange={(event) => updateSection(seatClass, "from_row", event.target.value)} />
                </label>
                <label>
                  {classLabel(seatClass)} to row
                  <input type="number" min={1} value={sectionValue(seatClass, "to_row")} onChange={(event) => updateSection(seatClass, "to_row", event.target.value)} />
                </label>
              </div>
            ))}
          </div>
          <h2>Prices (INR)</h2>
          <div className="field-grid">
            {priceClasses.map((seatClass) => (
              <label key={seatClass}>
                {classLabel(seatClass)} price
                <input
                  inputMode="decimal"
                  value={form.prices[seatClass] ?? ""}
                  onChange={(event) => patch({ prices: { ...form.prices, [seatClass]: event.target.value } })}
                />
              </label>
            ))}
          </div>
          <div className="form-actions">
            <button className="button button-secondary" type="submit" disabled={pending}>
              {status === "published" || status === "cancelled" ? "Save changes" : "Save draft"}
            </button>
            {status !== "published" && (
              <button className="button button-primary" type="button" disabled={pending} onClick={() => void save(true)}>
                {status === "cancelled" ? "Publish again" : "Publish"}
              </button>
            )}
            {scheduleId && status !== "cancelled" && (
              <button className="button button-danger" type="button" disabled={pending} onClick={() => setConfirmCancel(true)}>
                Cancel schedule
              </button>
            )}
          </div>
          {confirmCancel && (
            <div className="confirm-box">
              <p>Cancel this schedule? It leaves search results. Confirmed bookings must be handled before this is allowed.</p>
              <div className="form-actions">
                <button className="button button-danger" type="button" disabled={pending} onClick={() => void cancelSchedule()}>
                  Confirm cancel
                </button>
                <button className="button button-ghost" type="button" onClick={() => setConfirmCancel(false)}>Keep schedule</button>
              </div>
            </div>
          )}
        </div>
        <aside className="panel seat-panel">
          <h2>Seat map</h2>
          {layoutError ? <p className="banner banner-error">{layoutError}</p> : (
            <p className="muted">{Object.entries(counts).map(([seatClass, count]) => `${count} ${classLabel(seatClass).toLowerCase()}`).join(" · ")}</p>
          )}
          {!layoutError && (
            <div className="seat-map" aria-hidden="true">
              {Array.from({ length: rows }, (_, index) => index + 1).map((row) => (
                <div className="seat-row" key={row}>
                  <span className="row-index">{row}</span>
                  {columns.map((column) => {
                    const seatClass = rowClass(form, row);
                    return <span className={`seat seat-${seatClass}`} key={`${row}${column}`}>{row}{column}</span>;
                  })}
                </div>
              ))}
            </div>
          )}
        </aside>
      </form>
    </div>
  );
}

function StopEditor({
  label,
  points,
  onChange,
  onPoint,
}: {
  label: string;
  points: StopInput[];
  onChange: (points: StopInput[]) => void;
  onPoint: (index: number, field: keyof StopInput, value: string) => void;
}) {
  return (
    <fieldset className="stops">
      <legend>{label}</legend>
      {points.map((point, index) => (
        <div className="stop-row" key={`${label}-${index}`}>
          <input
            aria-label={`${label} ${index + 1} name`}
            placeholder="Stop name"
            value={point.name}
            onChange={(event) => onPoint(index, "name", event.target.value)}
          />
          <input
            aria-label={`${label} ${index + 1} time`}
            type="time"
            value={point.time_local}
            onChange={(event) => onPoint(index, "time_local", event.target.value)}
          />
          {points.length > 1 && (
            <button className="linkish" type="button" onClick={() => onChange(points.filter((_, pointIndex) => pointIndex !== index))}>
              Remove
            </button>
          )}
        </div>
      ))}
      <button className="linkish" type="button" onClick={() => onChange([...points, emptyStop()])}>Add stop</button>
    </fieldset>
  );
}
