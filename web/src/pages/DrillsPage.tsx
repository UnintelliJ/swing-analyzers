import { useMemo, useState } from "react";
import { api } from "../api";
import DrillCard from "../components/DrillCard";
import { useResource } from "../useResource";

export default function DrillsPage() {
  const catalog = useResource(() => api.catalog("golf"), []);
  const [fault, setFault] = useState<string>();
  const [query, setQuery] = useState("");

  const faultNames = useMemo(
    () => Object.fromEntries((catalog.data?.faults ?? []).map((f) => [f.key, f.name])),
    [catalog.data],
  );

  if (catalog.error) return <p className="error">{catalog.error}</p>;
  if (!catalog.data) return <p className="muted">Loading drills…</p>;

  const needle = query.trim().toLowerCase();
  const selectedFault = catalog.data.faults.find((f) => f.key === fault);
  const drills = catalog.data.drills
    .filter((d) => (!fault || d.faults.includes(fault)) &&
      (!needle || `${d.name} ${d.summary}`.toLowerCase().includes(needle)))
    // For a fault, show its drills best-first, as the fault ranks them.
    .sort((a, b) => selectedFault
      ? selectedFault.drills.indexOf(a.key) - selectedFault.drills.indexOf(b.key)
      : 0);

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Drill library</h1>
          <p className="muted">{catalog.data.drills.length} drills. Pick a fault to see what helps with it.</p>
        </div>
        <input className="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search drills" />
      </div>
      <div className="filter-chips">
        <button className={`chip${!fault ? " active" : ""}`} onClick={() => setFault(undefined)}>All</button>
        {catalog.data.faults.map((f) => (
          <button key={f.key} className={`chip${fault === f.key ? " active" : ""}`}
            onClick={() => setFault(fault === f.key ? undefined : f.key)}>
            {f.name}
          </button>
        ))}
      </div>
      {selectedFault && (
        <section className="card fault-intro">
          <h2>{selectedFault.name}</h2>
          <p>{selectedFault.summary}</p>
          <p className="muted small">{selectedFault.why_it_matters}</p>
        </section>
      )}
      <div className="drill-grid">
        {drills.map((d) => (
          <DrillCard key={d.key} drill={d} faultNames={d.faults.map((k) => faultNames[k] ?? k)} />
        ))}
      </div>
      {drills.length === 0 && <p className="muted">No drills match.</p>}
    </>
  );
}
