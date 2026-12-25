import { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
import type { Application, Job } from "../lib/types";
import { EmptyState } from "../components/EmptyState";

export function Dashboard() {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [applications, setApplications] = useState<Application[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([apiFetch<Job[]>("/jobs?limit=100"), apiFetch<Application[]>("/applications")])
      .then(([jobsData, applicationsData]) => {
        setJobs(jobsData);
        setApplications(applicationsData);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  if (error) {
    return <p className="text-sm text-red-600">Could not load your dashboard: {error}</p>;
  }

  const loading = jobs === null || applications === null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Dashboard</h1>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <p className="text-sm text-slate-500">Open jobs you can see</p>
          <p className="mt-1 text-3xl font-semibold text-slate-900">{loading ? "-" : `${jobs!.length}${jobs!.length >= 100 ? "+" : ""}`}</p>
        </div>
        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <p className="text-sm text-slate-500">Applications tracked</p>
          <p className="mt-1 text-3xl font-semibold text-slate-900">
            {loading ? "-" : applications!.length}
          </p>
        </div>
      </div>

      {!loading && jobs!.length === 0 && applications!.length === 0 && (
        <EmptyState
          title="Nothing here yet"
          description="Paste a job you're interested in, or build out your profile, to get started."
        />
      )}
    </div>
  );
}
