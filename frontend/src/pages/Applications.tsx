import { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
import type { Application } from "../lib/types";
import { EmptyState } from "../components/EmptyState";

const STATUSES = ["applied", "interviewing", "offer", "rejected", "withdrawn"];

export function Applications() {
  const [applications, setApplications] = useState<Application[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  function load() {
    apiFetch<Application[]>("/applications")
      .then(setApplications)
      .catch((err: Error) => setError(err.message));
  }

  useEffect(load, []);

  async function updateStatus(id: string, status: string) {
    try {
      await apiFetch<Application>(`/applications/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (error) {
    return <p className="text-sm text-red-600">Could not load applications: {error}</p>;
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Applications</h1>

      {applications === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : applications.length === 0 ? (
        <EmptyState
          title="No applications tracked yet"
          description="Apply to a job from the Jobs page, then track its progress here."
        />
      ) : (
        <ul className="space-y-2">
          {applications.map((app) => (
            <li
              key={app.id}
              className="flex flex-col gap-2 rounded-lg border border-slate-200 bg-white px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
            >
              <div>
                <p className="text-sm text-slate-500">Job ID: {app.job_id}</p>
                {app.notes && <p className="text-sm text-slate-600">{app.notes}</p>}
              </div>
              <select
                value={app.status}
                onChange={(e) => updateStatus(app.id, e.target.value)}
                className="rounded-md border border-slate-300 px-2 py-1.5 text-sm"
              >
                {STATUSES.map((status) => (
                  <option key={status} value={status}>
                    {status}
                  </option>
                ))}
              </select>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
