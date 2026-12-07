import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, type Fault, type Metric, type Observation, type ShotOutcome, type SwingDetail } from "../api";
import CoachingPanel from "../components/CoachingPanel";
import MetricsPanel from "../components/MetricsPanel";
import ReportPicker from "../components/ReportPicker";
import SwingViewer, { type ViewerHandle } from "../components/SwingViewer";
import TeachTapePanel from "../components/TeachTapePanel";
import { formatDate, OUTCOME_LABELS, VIEW_LABELS } from "../format";
import { useResource } from "../useResource";

export default function SwingPage() {
  const swingId = Number(useParams().swingId);
  const detail = useResource(() => api.swing(swingId), [swingId]);
  const catalog = useResource(() => api.catalog("golf"), []);
  const pose = useResource(async () => {
    const d = await api.swing(swingId);
    return api.pose(d.recording.id, d.swing.start_frame, d.swing.end_frame);
  }, [swingId]);
  const reports = useResource(() => api.reports(swingId), [swingId]);
  const navigate = useNavigate();
  const profileId = detail.data?.profile.id;
  const view = detail.data?.recording.camera_view;
  const others = useResource(async () => (profileId ? api.swings(profileId, view) : []), [profileId, view]);
  const claude = useResource(api.claudeStatus, []);
  const viewer = useRef<ViewerHandle>(null);
  // One selection at a time: a fault or observation (coaching) or a metric (measurements).
  const [selected, setSelected] = useState<{ fault?: Fault; metric?: Metric; observation?: [Observation, number] }>({});
  const [tab, setTab] = useState<"coaching" | "measurements">("coaching");
  const [reportId, setReportId] = useState<number | null>(null); // null = rule-based report

  useEffect(() => { setSelected({}); setReportId(null); }, [swingId]);
  useEffect(() => setSelected({}), [reportId]);

  // Poll while Claude is working on a report for this swing.
  const running = reports.data?.some((r) => r.status === "running");
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => void reports.reload(), 3000);
    return () => clearInterval(timer);
  }, [running, reports]);

  const error = detail.error ?? pose.error ?? catalog.error;
  if (error) return <p className="error">{error}</p>;
  const d = detail.data;
  if (!d || !pose.data || !catalog.data) return <p className="muted">Loading swing…</p>;

  const position = d.siblings.indexOf(d.swing.id);
  const previous = d.siblings[position - 1];
  const next = d.siblings[position + 1];
  const fps = d.recording.effective_fps ?? 0; // real-time frame rate

  function selectMetric(metric: Metric) {
    const closing = selected.metric?.key === metric.key;
    setSelected(closing ? {} : { metric });
    if (!closing) {
      // "Show me": jump to the last phase the metric compares (e.g. impact).
      const target = d!.phases.find((p) => p.key === metric.phases[metric.phases.length - 1]);
      if (target) viewer.current?.seek(target.frame);
    }
  }

  function selectFault(fault: Fault) {
    const closing = selected.fault?.key === fault.key;
    setSelected(closing ? {} : { fault });
    if (!closing && fault.phase_frame !== null) viewer.current?.seek(fault.phase_frame);
  }

  function selectObservation(observation: Observation, index: number) {
    const closing = selected.observation?.[1] === index;
    setSelected(closing ? {} : { observation: [observation, index] });
    if (!closing && observation.phase_frame !== null) viewer.current?.seek(observation.phase_frame);
  }

  function showPhase(phase: string) {
    const target = d!.phases.find((p) => p.key === phase);
    if (target) viewer.current?.seek(target.frame);
  }

  const report = reports.data?.find((r) => r.id === reportId);
  const coaching = report?.coaching ?? d.coaching;
  const reportLabel = report ? (report.source === "claude_code" ? "Claude Code" : "Claude") : "rule-based";

  // Phases to emphasise on the timeline: the fault's own phase plus every phase its evidence compares.
  const metricPhases = (key: string) => d.metrics.find((m) => m.key === key)?.phases ?? [];
  const observation = selected.observation;
  const highlight = selected.fault
    ? [...new Set([selected.fault.phase, ...selected.fault.evidence.flatMap((e) => metricPhases(e.metric_key))])]
    : observation ? [observation[0].phase] : selected.metric?.phases ?? [];

  return (
    <>
      <nav className="crumbs">
        <Link to="/">Golfers</Link> / <Link to={`/profiles/${d.profile.id}`}>{d.profile.name}</Link> /{" "}
        <Link to={`/sessions/${d.session.id}`}>{formatDate(d.session.started_at)}</Link> / Swing {d.swing.index + 1}
      </nav>
      <div className="page-head">
        <div>
          <h1>Swing {d.swing.index + 1}</h1>
          <p className="muted">
            {d.recording.camera_view && VIEW_LABELS[d.recording.camera_view]}
            {d.recording.view_detected && " (detected)"}
            {d.recording.club && ` · ${d.recording.club}`}
            {` · ${Math.round(fps)} fps · ${d.recording.original_name}`}
          </p>
        </div>
        <div className="pager">
          {(others.data?.length ?? 0) > 1 && (
            <select className="small-select" value="" aria-label="Compare with another swing"
              onChange={(e) => e.target.value && navigate(`/compare/${d.swing.id}/${e.target.value}`)}>
              <option value="">Compare with…</option>
              {others.data!.filter((s) => s.id !== d.swing.id).map((s) => (
                <option key={s.id} value={s.id}>
                  {new Date(s.started_at).toLocaleDateString(undefined, { month: "short", day: "numeric" })} · swing {s.index + 1}
                  {s.club ? ` · ${s.club}` : ""}{s.outcome ? ` · ${s.outcome}` : ""}
                </option>
              ))}
            </select>
          )}
          {previous && <Link className="button ghost small" to={`/swings/${previous}`}>← Swing {position}</Link>}
          {next && <Link className="button ghost small" to={`/swings/${next}`}>Swing {position + 2} →</Link>}
        </div>
      </div>

      {d.recording.slowmo_factor > 1 && d.recording.fps_override === null && (
        <p className="notice small">
          This looks like a slow-motion clip exported at normal speed ({d.recording.slowmo_factor.toFixed(0)}× slower),
          so timing is measured at {Math.round(fps)} fps. If that's wrong, change the frame rate on the session page.
        </p>
      )}
      {fps > 0 && fps < 60 && (
        <p className="notice small">
          Filmed at {Math.round(fps)} fps, so each frame is {Math.round(1000 / fps)} ms. Phase timing and tempo can be
          off by a frame. Slow-mo (120–240 fps) gives much sharper results.
        </p>
      )}
      {d.swing.phase_confidence < 0.5 && (
        <p className="notice small">
          Phase detection is unsure about this swing. Check the markers on the timeline before trusting the numbers.
        </p>
      )}

      <div className="swing-layout">
        <div>
          <SwingViewer
            ref={viewer}
            videoUrl={api.videoUrl(d.recording.id)}
            pose={pose.data}
            catalog={catalog.data}
            phases={d.phases}
            start={d.swing.start_frame}
            end={d.swing.end_frame}
            handedness={d.profile.handedness}
            realFps={fps}
            view={d.recording.camera_view}
            highlight={highlight}
            focusJoints={selected.fault?.joints ?? observation?.[0].joints ?? []}
            guides={selected.fault?.guides ?? []}
            markers={observation?.[0].point ? [{ ...observation[0].point, n: observation[1] + 1 }] : []}
            markerFrame={observation?.[0].phase_frame ?? null}
          />
          <SwingNotes key={d.swing.id} detail={d} onSaved={detail.reload} />
          <TeachTapePanel swingId={d.swing.id} reportId={report?.coaching ? report.id : null}
            reportLabel={report?.coaching ? reportLabel : "rule-based"} />
        </div>
        <aside className="card side-panel">
          <div className="tabs" role="tablist">
            <button role="tab" aria-selected={tab === "coaching"} className={tab === "coaching" ? "active" : ""}
              onClick={() => setTab("coaching")}>
              Coaching{d.faults.length > 0 && <span className="tab-count">{d.faults.length}</span>}
            </button>
            <button role="tab" aria-selected={tab === "measurements"} className={tab === "measurements" ? "active" : ""}
              onClick={() => setTab("measurements")}>
              Measurements
            </button>
          </div>
          {tab === "coaching" ? (
            <>
              <ReportPicker swingId={d.swing.id} reports={reports.data ?? []} claude={claude.data}
                selected={reportId} onSelect={setReportId} onChanged={reports.reload} />
              {(!report || report.coaching) && (
                <CoachingPanel coaching={coaching} faults={d.faults} selectedFault={selected.fault?.key}
                  selectedObservation={observation?.[1]} onSelectFault={selectFault}
                  onSelectObservation={selectObservation} onSelectPhase={showPhase}
                  onAddDrill={async (index, drillKey, faultKey) => {
                    if (report?.coaching) await api.assignFromReport(report.id, index);
                    else await api.assignDrill(d.profile.id, drillKey, faultKey);
                  }} />
              )}
            </>
          ) : (
            <>
              <p className="muted small">Tap a measurement to jump to where it's taken.</p>
              <MetricsPanel metrics={d.metrics} selected={selected.metric?.key} onSelect={selectMetric} />
            </>
          )}
        </aside>
      </div>
    </>
  );
}

function SwingNotes({ detail, onSaved }: { detail: SwingDetail; onSaved: () => Promise<void> }) {
  const [outcome, setOutcome] = useState<ShotOutcome | null>(detail.swing.shot_outcome);
  const [note, setNote] = useState(detail.swing.feel_note ?? "");
  const [state, setState] = useState<"idle" | "saving" | "saved" | "error">("idle");

  async function save(nextOutcome = outcome, nextNote = note) {
    setState("saving");
    try {
      await api.updateSwing(detail.swing.id, nextOutcome, nextNote.trim() || null);
      setState("saved");
      await onSaved();
    } catch {
      setState("error");
    }
  }

  return (
    <section className="card notes">
      <h2>What happened?</h2>
      <p className="muted small">Ball flight is the best clue to what's causing a fault, so it's worth tagging.</p>
      <div className="outcomes">
        {(Object.keys(OUTCOME_LABELS) as ShotOutcome[]).map((o) => (
          <button key={o} className={`chip${outcome === o ? " active" : ""}`}
            onClick={() => { const value = outcome === o ? null : o; setOutcome(value); void save(value); }}>
            {OUTCOME_LABELS[o]}
          </button>
        ))}
      </div>
      <label className="form">
        How did it feel?
        <textarea rows={2} value={note} maxLength={2000} onChange={(e) => { setNote(e.target.value); setState("idle"); }}
          onBlur={() => note !== (detail.swing.feel_note ?? "") && void save()}
          placeholder="e.g. felt quick from the top, tried to hold the finish" />
      </label>
      <p className="muted small save-state">
        {state === "saving" ? "Saving…" : state === "saved" ? "Saved" : state === "error" ? "Couldn't save" : ""}
      </p>
    </section>
  );
}
