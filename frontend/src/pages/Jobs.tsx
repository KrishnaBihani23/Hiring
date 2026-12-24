import { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
import type { Job } from "../lib/types";
import { EmptyState } from "../components/EmptyState";

export function Jobs() {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [jobUrl, setJobUrl] = useState("");
  const [submitting, setSubmitting] = useState(false);

  function loadJobs() {
    apiFetch<Job[]>("/jobs")
      .then(setJobs)
      .catch((err: Error) => setError(err.message));
  }

  useEffect(loadJobs, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    try {
      await apiFetch<Job>("/jobs", {
        method: "POST",
        body: JSON.stringify({ title, description: description || null, job_url: jobUrl || null }),
      });
      setTitle("");
      setDescription("");
      setJobUrl("");
      setShowForm(false);
      loadJobs();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  if (error) {
    return <p className="text-sm text-red-600">Could not load jobs: {error}</p>;
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold text-slate-900">Jobs</h1>
        <button
          onClick={() => setShowForm((v) => !v)}
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
        >
          {showForm ? "Cancel" : "Paste a job"}
        </button>
      </div>

      {showForm && (
        <form onSubmit={handleSubmit} className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
          <input
            required
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Job title"
            className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
          <textarea
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Job description (optional)"
            rows={4}
            className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
          <input
            value={jobUrl}
            onChange={(e) => setJobUrl(e.target.value)}
            placeholder="Job link (optional)"
            className="w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
          <button
            type="submit"
            disabled={submitting}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {submitting ? "Saving..." : "Save job"}
          </button>
        </form>
      )}

      {jobs === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : jobs.length === 0 ? (
        <EmptyState
          title="No jobs yet"
          description="Shared job listings will show up here once they're added, or paste one yourself above."
        />
      ) : (
        <ul className="space-y-3">
          {jobs.map((job) => (
            <li key={job.id} className="rounded-lg border border-slate-200 bg-white p-4">
              <p className="font-medium text-slate-900">{job.title}</p>
              {job.location && <p className="text-sm text-slate-500">{job.location}</p>}
              {job.description && (
                <p className="mt-2 line-clamp-2 text-sm text-slate-600">{job.description}</p>
              )}
              {job.job_url && (
                <a
                  href={job.job_url}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-2 inline-block text-sm text-blue-600 hover:underline"
                >
                  View posting
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
