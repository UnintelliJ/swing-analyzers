import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import ProfileForm from "../components/ProfileForm";
import { useResource } from "../useResource";

export default function ProfilesPage() {
  const profiles = useResource(api.profiles, []);
  const [creating, setCreating] = useState(false);
  const navigate = useNavigate();

  return (
    <>
      <div className="page-head">
        <div>
          <h1>Golfers</h1>
          <p className="muted">Pick a golfer to see their sessions, or add someone new.</p>
        </div>
        {!creating && <button className="button primary" onClick={() => setCreating(true)}>New golfer</button>}
      </div>

      {creating && (
        <section className="card">
          <h2>New golfer</h2>
          <ProfileForm
            submitLabel="Create golfer"
            onCancel={() => setCreating(false)}
            onSubmit={async (input) => {
              const profile = await api.createProfile(input);
              navigate(`/profiles/${profile.id}`);
            }}
          />
        </section>
      )}

      {profiles.error && <p className="error">Couldn't load golfers: {profiles.error}</p>}
      {profiles.data && profiles.data.length === 0 && !creating && (
        <div className="empty-state">
          <p>No golfers yet.</p>
          <button className="button primary" onClick={() => setCreating(true)}>Add your first golfer</button>
        </div>
      )}
      <div className="grid">
        {profiles.data?.map((p) => (
          <Link key={p.id} to={`/profiles/${p.id}`} className="card profile-card">
            <div className="avatar" aria-hidden="true">{p.name.slice(0, 1).toUpperCase()}</div>
            <div>
              <h3>{p.name}</h3>
              <p className="muted small">
                {p.handedness === "right" ? "Right-handed" : "Left-handed"}
                {p.handicap !== null && ` · ${p.handicap} hcp`}
                {p.typical_miss && ` · ${p.typical_miss}`}
              </p>
            </div>
          </Link>
        ))}
      </div>
    </>
  );
}
