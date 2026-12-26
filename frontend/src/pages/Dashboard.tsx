import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "../lib/api";
import type { Application, Job, JobMatch } from "../lib/types";
import { EmptyState } from "../components/EmptyState";
import { MatchCard } from "../components/matching/MatchCard";

const RECOMMENDED = 5;
const RECOMMENDED_MIN_SCORE = 50;

export function Dashboard() {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [applications, setApplications] = useState<Application[] | null>(null);
  const [recommended, setRecommended] = useState<JobMatch[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([apiFetch<Job[]>("/jobs?limit=100"), apiFetch<Application[]>("/applications")])
      .then(([jobsData, applicationsData]) => {
        setJobs(jobsData);
        setApplications(applicationsData);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  // Recommended jobs are the user's own best matches. They are a separate
  // request so a profile with no matches yet does not hold up the page.
  useEffect(() => {
    apiFetch<JobMatch[]>(
      `/matching/matches?min_score=${RECOMMENDED_MIN_SCORE}&limit=${RECOMMENDED}&sort=match`,
    )
      .then(setRecommended)
      .catch(() => setRecommended([]));
  }, []);

  async function setNotInterested(jobId: string, value: boolean) {
    await apiFetch(`/matching/not-interested/${jobId}`, { method: value ? "POST" : "DELETE" });
    setRecommended((list) => (list ?? []).filter((m) => m.job_id !== jobId));
  }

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

      <section className="space-y-3" aria-labelledby="recommended-heading">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="recommended-heading" className="text-lg font-semibold text-slate-900">
            Recommended for you
          </h2>
          <Link className="text-sm text-blue-700 hover:underline" to="/matches">
            See all matches
          </Link>
        </div>
        {recommended === null ? (
          <p className="text-sm text-slate-500">Loading...</p>
        ) : recommended.length === 0 ? (
          <EmptyState
            title="No recommendations yet"
            description="Confirm your profile details and save your job preferences, then score the open jobs on the Matches page."
            action={<Link className="text-blue-700 hover:underline" to="/matches">Go to Matches</Link>}
          />
        ) : (
          <>
            <ul className="space-y-3">
              {recommended.map((match) => (
                <MatchCard key={match.id} match={match} onNotInterested={setNotInterested} />
              ))}
            </ul>
            <p className="text-xs text-slate-500">{recommended[0].score_meaning}</p>
          </>
        )}
      </section>

      {!loading && jobs!.length === 0 && applications!.length === 0 && (
        <EmptyState
          title="Nothing here yet"
          description="Paste a job you're interested in, or build out your profile, to get started."
        />
      )}
    </div>
  );
}
