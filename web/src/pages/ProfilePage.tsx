import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import ConfirmButton from "../components/ConfirmButton";
import ProfileForm from "../components/ProfileForm";
import { formatDate } from "../format";
import { useResource } from "../useResource";

export default function ProfilePage() {
  const profileId = Number(useParams().profileId);
  const profile = useResource(() => api.profile(profileId), [profileId]);
  const sessions = useResource(() => api.sessions(profileId), [profileId]);
  const [editing, setEditing] = useState(false);
  const [location, setLocation] = useState("");
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  if (profile.error) return <p className="error">{profile.error}</p>;
  const p = profile.data;
  if (!p) return <p className="muted">Loading…</p>;

  async function startSession(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    try {
      const session = await api.createSession(profileId, location.trim() || null);
      navigate(`/sessions/${session.id}`);
    } finally {
      setBusy(false);
    }
  }


  return (
    <>
      <nav className="crumbs"><Link to="/">Golfers</Link> / {p.name}</nav>
      <div className="page-head">
        <div>
          <h1>{p.name}</h1>
          <p className="muted">
            {p.handedness === "right" ? "Right-handed" : "Left-handed"}
            {p.height_cm !== null && ` · ${p.height_cm} cm`}
            {p.handicap !== null && ` · ${p.handicap} handicap`}
          </p>
        </div>
        <div className="pager">
          <Link className="button primary" to={`/profiles/${profileId}/progress`}>Progress</Link>
          {!editing && <button className="button ghost" onClick={() => setEditing(true)}>Edit profile</button>}
        </div>
      </div>

      {editing ? (
        <section className="card">
          <ProfileForm
            initial={p}
            submitLabel="Save"
            onCancel={() => setEditing(false)}
            onSubmit={async (input) => {
              await api.updateProfile(profileId, input);
              await profile.reload();
              setEditing(false);
            }}
          />
          <hr />
          <ConfirmButton label="Delete golfer" className="button danger"
            prompt={`Delete ${p.name} and all their sessions and videos? This can't be undone.`}
            onConfirm={async () => { await api.deleteProfile(profileId); navigate("/"); }} />
        </section>
      ) : (
        (p.typical_miss || p.goals) && (
          <section className="card facts">
            {p.typical_miss && <div><span className="label">Typical miss</span>{p.typical_miss}</div>}
            {p.goals && <div><span className="label">Goals</span>{p.goals}</div>}
          </section>
        )
      )}

      <section className="card">
        <h2>Start a practice session</h2>
        <form className="inline-form" onSubmit={startSession}>
          <input value={location} onChange={(e) => setLocation(e.target.value)} placeholder="Where? (optional)" maxLength={200} />
          <button className="button primary" disabled={busy}>Start session</button>
        </form>
      </section>

      <h2 className="section-title">Sessions</h2>
      {sessions.data?.length === 0 && <p className="muted">No sessions yet.</p>}
      <div className="list">
        {sessions.data?.map((s) => (
          <Link key={s.id} to={`/sessions/${s.id}`} className="list-row">
            <div>
              <strong>{formatDate(s.started_at)}</strong>
              {s.location && <span className="muted"> · {s.location}</span>}
            </div>
            <span className="muted small">
              {s.recording_count} video{s.recording_count === 1 ? "" : "s"} · {s.swing_count} swing{s.swing_count === 1 ? "" : "s"}
            </span>
          </Link>
        ))}
      </div>
    </>
  );
}
