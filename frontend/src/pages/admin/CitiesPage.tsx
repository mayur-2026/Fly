import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "../../api";
import type { City } from "../../types";

export function CitiesPage() {
  const [cities, setCities] = useState<City[]>([]);
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [timezone, setTimezone] = useState("America/New_York");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);

  function load() {
    api<City[]>("/api/cities")
      .then(setCities)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Could not load cities"));
  }

  useEffect(() => {
    load();
  }, []);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setPending(true);
    setError("");
    try {
      await api<City>("/api/cities", {
        method: "POST",
        body: JSON.stringify({ name, code, timezone }),
      });
      setName("");
      setCode("");
      setTimezone("America/New_York");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add the city");
    } finally {
      setPending(false);
    }
  }

  async function remove(city: City) {
    setError("");
    try {
      await api(`/api/cities/${city.id}`, { method: "DELETE" });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove the city");
    }
  }

  return (
    <div className="page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Master data</p>
          <h1>Cities</h1>
          <p className="lede">Departure times are entered in the origin city’s timezone and stored in UTC. Search will use the local journey date.</p>
        </div>
      </header>
      {error && <p className="banner banner-error">{error}</p>}
      <form className="inline-form panel" onSubmit={onSubmit}>
        <label>
          City name
          <input value={name} onChange={(event) => setName(event.target.value)} required />
        </label>
        <label>
          Code
          <input value={code} onChange={(event) => setCode(event.target.value.toUpperCase())} maxLength={8} required />
        </label>
        <label>
          Timezone
          <input value={timezone} onChange={(event) => setTimezone(event.target.value)} required />
        </label>
        <button className="button button-primary" type="submit" disabled={pending}>Add city</button>
      </form>
      <div className="table-wrap panel">
        <table>
          <thead>
            <tr>
              <th>City</th>
              <th>Code</th>
              <th>Timezone</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {cities.map((city) => (
              <tr key={city.id}>
                <td>{city.name}</td>
                <td>{city.code}</td>
                <td>{city.timezone}</td>
                <td className="row-actions">
                  <button className="linkish" type="button" onClick={() => remove(city)}>Remove</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
