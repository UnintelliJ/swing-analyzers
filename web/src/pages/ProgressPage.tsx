import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type CameraView, type Progress, type Trend } from "../api";
import DrillTracker from "../components/DrillTracker";
import FaultHeatmap from "../components/FaultHeatmap";
import ProgressReviewPanel from "../components/ProgressReviewPanel";
import TrendChart, { ChangeBadge } from "../components/TrendChart";
import { formatValue, GROUP_LABELS, OUTCOME_LABELS } from "../format";
import { useResource } from "../useResource";

const GROUP_ORDER: Trend["group"][] = ["tempo", "head", "body", "posture", "arms"];

export default function ProgressPage() {
  const profileId = Number(useParams().profileId);
  const [view, setView] = useState<CameraView>();
  const profile = useResource(() => api.profile(profileId), [profileId]);
  const progress = useResource(() => api.progress(profileId, view), [profileId, view]);
  const drills = useResource(() => api.drills(profileId), [profileId]);
  const reviews = useResource(() => api.reviews(profileId), [profileId]);
  const catalog = useResource(() => api.catalog("golf"), []);
  const claude = useResource(api.claudeStatus, []);

  const reviewing = reviews.data?.some((r) => r.status === "running");
  useEffect(() => {
    if (!reviewing) return;
    const timer = setInterval(() => void reviews.reload(), 3000);
    return () => clearInterval(timer);
  }, [reviewing, reviews]);

  const error = profile.error ?? progress.error ?? catalog.error;
  if (error) return <p className="error">{error}</p>;
  const p = progress.data;
  if (!p || !profile.data || !catalog.data) return <p className="muted">Loading progress…</p>;

  const total = p.sessions.reduce((n, s) => n + s.swings, 0);
  const viewLabel = p.views.find((v) => v.view === p.view)?.label ?? "";
  const reloadAll = async () => { await Promise.all([drills.reload(), reviews.reload()]); };

  return (
    <>
      <nav className="crumbs">
        <Link to="/">Golfers</Link> / <Link to={`/profiles/${profileId}`}>{profile.data.name}</Link> / Progress
      </nav>
      <div className="page-head">
        <div>
          <h1>Progress</h1>
          <p className="muted">{total} swing{total === 1 ? "" : "s"} across {p.sessions.length} session{p.sessions.length === 1 ? "" : "s"} · {viewLabel}</p>
        </div>
      </div>

      {p.views.length > 1 && (
        <div className="filter-row">
          <div className="segmented" role="group" aria-label="Camera angle">
            {p.views.map((v) => (
              <button key={v.view} className={v.view === p.view ? "active" : ""} onClick={() => setView(v.view)}>
                {v.label} ({v.swings})
              </button>
            ))}
          </div>
          <span className="small muted">Measurements differ by camera angle, so each angle has its own trends.</span>
        </div>
      )}

      <div className="progress-layout">
        <div className="progress-main">
          <Changes progress={p} />

          {GROUP_ORDER.map((group) => {
            const trends = p.metrics.filter((m) => m.group === group);
            if (trends.length === 0) return null;
            return (
              <section key={group}>
                <h2 className="section-title">{GROUP_LABELS[group]}</h2>
                <div className="trend-grid">
                  {trends.map((t) => <TrendChart key={t.key} trend={t} sessions={p.sessions} />)}
                </div>
              </section>
            );
          })}

          <section>
            <h2 className="section-title">How often each fault shows up</h2>
            <div className="card"><FaultHeatmap progress={p} /></div>
          </section>

          {p.outcomes.length > 0 && (
            <section>
              <h2 className="section-title">Ball flight</h2>
              <div className="card"><Outcomes progress={p} /></div>
            </section>
          )}
        </div>

        <aside className="progress-side">
          <ProgressReviewPanel profileId={profileId} reviews={reviews.data ?? []} claude={claude.data} onChanged={reloadAll} />
          <DrillTracker profileId={profileId} drills={drills.data ?? []} catalog={catalog.data} onChanged={reloadAll} />
        </aside>
      </div>
    </>
  );
}

function Changes({ progress }: { progress: Progress }) {
  const moved = progress.metrics.filter((m) => m.change && m.change.verdict !== "steady");
  const latest = progress.sessions[progress.sessions.length - 1];
  if (progress.sessions.length < 2) {
    return <p className="notice small">One session so far. Film another and this page will show what's changing.</p>;
  }
  return (
    <section>
      <h2 className="section-title">
        What's changed in your latest session{latest?.location ? ` (${latest.location})` : ""}
      </h2>
      {moved.length === 0 ? (
        <p className="muted small">Nothing moved beyond your normal swing-to-swing variation.</p>
      ) : (
        <div className="tiles">
          {moved.map((m) => (
            <div key={m.key} className="tile">
              <span className="tile-label">{m.label}</span>
              <span className="tile-value">{formatValue(m.change!.recent, m.unit)}</span>
              <span className="tile-delta small">
                <ChangeBadge trend={m} />{" "}
                <span className="muted">from {formatValue(m.change!.baseline, m.unit)}</span>
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}

function Outcomes({ progress }: { progress: Progress }) {
  const max = Math.max(...progress.outcomes.map((o) => o.count));
  return (
    <ul className="outcome-bars small">
      {progress.outcomes.map((o) => (
        <li key={o.outcome}>
          <span className="outcome-name">{OUTCOME_LABELS[o.outcome]}</span>
          <span className="outcome-bar"><span style={{ width: `${(o.count / max) * 100}%` }} /></span>
          <span className="outcome-count">{o.count}</span>
        </li>
      ))}
    </ul>
  );
}
