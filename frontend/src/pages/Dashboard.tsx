import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "../lib/api";
import type { Application, ApplicationSummary, Job, Recommendations } from "../lib/types";
import { EmptyState } from "../components/EmptyState";
import { MatchCard } from "../components/matching/MatchCard";

const RECOMMENDED = 5;
const RECOMMENDED_MIN_SCORE = 50;

export function Dashboard() {
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [applications, setApplications] = useState<Application[] | null>(null);
  const [tracker, setTracker] = useState<ApplicationSummary | null>(null);
  const [picks, setPicks] = useState<Recommendations | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([apiFetch<Job[]>("/jobs?limit=100"), apiFetch<Application[]>("/applications")])
      .then(([jobsData, applicationsData]) => {
        setJobs(jobsData);
        setApplications(applicationsData);
      })
      .catch((err: Error) => setError(err.message));
  }, []);

  // Recommended jobs come from the matching service, which keeps unrelated
  // kinds of work and senior roles out. A separate request, so a profile with
  // no matches yet does not hold up the page.
  useEffect(() => {
    apiFetch<ApplicationSummary>("/applications/summary")
      .then(setTracker)
      .catch(() => setTracker(null));
  }, []);

  useEffect(() => {
    apiFetch<Recommendations>(
      `/matching/recommended?min_score=${RECOMMENDED_MIN_SCORE}&limit=${RECOMMENDED}`,
    )
      .then(setPicks)
      .catch(() => setPicks(null));
  }, []);

  async function setNotInterested(jobId: string, value: boolean) {
    await apiFetch(`/matching/not-interested/${jobId}`, { method: value ? "POST" : "DELETE" });
    setPicks((current) =>
      current
        ? {
            ...current,
            recommended: current.recommended.filter((m) => m.job_id !== jobId),
            not_enough_details: current.not_enough_details.filter((m) => m.job_id !== jobId),
          }
        : current,
    );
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

      {tracker && (tracker.total > 0 || tracker.interviews.length > 0) && (
        <section className="space-y-3" aria-labelledby="tracker-heading">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <h2 id="tracker-heading" className="text-lg font-semibold text-slate-900">
              Your applications
            </h2>
            <Link className="text-sm text-blue-700 hover:underline" to="/applications">
              Open the tracker
            </Link>
          </div>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {[
              ["Active", tracker.active],
              ["Applied", tracker.by_status.applied ?? 0],
              ["Interviews", tracker.by_status.interview ?? 0],
              ["Offers", tracker.by_status.offer ?? 0],
            ].map(([label, value]) => (
              <div key={String(label)} className="rounded-lg border border-slate-200 bg-white p-4">
                <p className="text-xs text-slate-500">{label}</p>
                <p className="mt-1 text-2xl font-semibold text-slate-900">{value}</p>
              </div>
            ))}
          </div>
          {(tracker.interviews.length > 0 || tracker.follow_ups.length > 0 || tracker.overdue.length > 0) && (
            <div className="grid gap-3 sm:grid-cols-2" data-testid="tracker-upcoming">
              {tracker.interviews.length > 0 && (
                <div className="rounded border border-violet-200 bg-violet-50 p-3 text-sm">
                  <p className="font-medium text-violet-900">Interviews in the next week</p>
                  <ul className="mt-1 space-y-0.5 text-violet-800">
                    {tracker.interviews.map((a) => (
                      <li key={a.id}>
                        {a.job_title} at {a.company_name ?? "a company"} &mdash;{" "}
                        {new Date(a.interview_at!).toLocaleString("en-IN", {
                          timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short",
                        })}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {(tracker.follow_ups.length > 0 || tracker.overdue.length > 0) && (
                <div className="rounded border border-amber-200 bg-amber-50 p-3 text-sm">
                  <p className="font-medium text-amber-900">Follow-ups due</p>
                  <ul className="mt-1 space-y-0.5 text-amber-800">
                    {tracker.overdue.map((a) => (
                      <li key={a.id}>
                        <strong>Overdue:</strong> {a.job_title} &mdash; was due {a.follow_up_on}
                      </li>
                    ))}
                    {tracker.follow_ups.map((a) => (
                      <li key={a.id}>{a.job_title} &mdash; due {a.follow_up_on}</li>
                    ))}
                  </ul>
                  <p className="mt-1 text-xs text-amber-700">Dates are in Indian time.</p>
                </div>
              )}
            </div>
          )}
        </section>
      )}

      <section className="space-y-3" aria-labelledby="recommended-heading">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="recommended-heading" className="text-lg font-semibold text-slate-900">
            Recommended for you
          </h2>
          <Link className="text-sm text-blue-700 hover:underline" to="/matches">
            See all matches
          </Link>
        </div>
        {picks === null ? (
          <p className="text-sm text-slate-500">Loading...</p>
        ) : picks.needs_roles ? (
          /* Without a saved role there is nothing to recommend against, so we
             ask rather than guess. */
          <EmptyState
            title="Which roles are you looking for?"
            description={picks.message ?? "Add the roles you want on your profile, so recommendations match the kind of work you are after."}
            action={<Link className="text-blue-700 hover:underline" to="/profile">Add your roles</Link>}
          />
        ) : picks.recommended.length === 0 && picks.not_enough_details.length === 0 ? (
          <EmptyState
            title="No recommendations yet"
            description="Confirm your profile details and save your job preferences, then score the open jobs on the Matches page."
            action={<Link className="text-blue-700 hover:underline" to="/matches">Go to Matches</Link>}
          />
        ) : (
          <>
            {picks.recommended.length > 0 && (
              <ul className="space-y-3">
                {picks.recommended.map((match) => (
                  <MatchCard key={match.id} match={match} onNotInterested={setNotInterested} />
                ))}
              </ul>
            )}
            {picks.message && <p className="text-sm text-slate-600">{picks.message}</p>}
            {picks.not_enough_details.length > 0 && (
              <div className="space-y-2" data-testid="not-enough-details">
                <h3 className="text-sm font-semibold text-slate-700">Not enough details</h3>
                <p className="text-xs text-slate-500">
                  These postings do not say what they are looking for, so they are not scored as
                  recommendations. Open them to see for yourself.
                </p>
                <ul className="space-y-3">
                  {picks.not_enough_details.map((match) => (
                    <MatchCard key={match.id} match={match} onNotInterested={setNotInterested} />
                  ))}
                </ul>
              </div>
            )}
            <p className="text-xs text-slate-500">
              This score is how well a posting lines up with your profile. It is not a chance of being
              selected.
            </p>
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
