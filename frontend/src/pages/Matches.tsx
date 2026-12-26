import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "../lib/api";
import type { JobMatch, MatchRunSummary } from "../lib/types";
import { EmptyState } from "../components/EmptyState";
import { MatchCard } from "../components/matching/MatchCard";

const PAGE = 25;

const CONFIDENCE_HELP: Record<string, string> = {
  high: "Nearly everything needed to judge this job was stated.",
  medium: "Some of what was needed is not stated.",
  low: "Too little is stated to be sure.",
};

export function Matches() {
  const [matches, setMatches] = useState<JobMatch[] | null>(null);
  const [summary, setSummary] = useState<MatchRunSummary | null>(null);
  const [minScore, setMinScore] = useState(40);
  const [confidence, setConfidence] = useState("");
  const [locationMatch, setLocationMatch] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const search = new URLSearchParams({ min_score: String(minScore), limit: String(PAGE) });
    if (confidence) search.set("confidence", confidence);
    if (locationMatch) search.set("location_match", locationMatch);
    try {
      setMatches(await apiFetch<JobMatch[]>(`/matching/matches?${search.toString()}`));
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [minScore, confidence, locationMatch]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run() {
    setRunning(true);
    setError(null);
    try {
      setSummary(await apiFetch<MatchRunSummary>("/matching/run", { method: "POST" }));
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setRunning(false);
    }
  }

  const select = "mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-sm";

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Matches</h1>
          <p className="text-sm text-slate-600">
            Open jobs scored against your profile and preferences. Every reason points at something
            written in your profile or in the posting; anything a posting leaves out is shown as not
            mentioned and lowers the confidence.
          </p>
        </div>
        <button
          type="button"
          onClick={run}
          disabled={running}
          className="rounded bg-blue-700 px-3 py-2 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-60"
        >
          {running ? "Scoring..." : "Score jobs now"}
        </button>
      </div>

      {summary && (
        <p className="rounded border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
          Scored {summary.jobs_scored} open jobs. Confidence: {summary.confidence.high} high,{" "}
          {summary.confidence.medium} medium, {summary.confidence.low} low.{" "}
          {summary.location_match.company_only > 0 && (
            <span className="text-amber-700">
              {summary.location_match.company_only} are at a company in a city you want, but their posting did not
              mention a location, so they count as a partial location match only.
            </span>
          )}
          {!summary.has_preferences && (
            <>
              {" "}
              <Link className="text-blue-700 hover:underline" to="/profile">
                Set your job preferences
              </Link>{" "}
              to improve these scores.
            </>
          )}
        </p>
      )}

      <form className="grid gap-3 sm:grid-cols-3" onSubmit={(e) => e.preventDefault()} aria-label="Filter matches">
        <label className="text-xs font-medium text-slate-600">
          Minimum score
          <select className={select} value={minScore} onChange={(e) => setMinScore(Number(e.target.value))}>
            <option value={0}>Any</option>
            <option value={40}>40+</option>
            <option value={60}>60+</option>
            <option value={80}>80+</option>
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Confidence
          <select className={select} value={confidence} onChange={(e) => setConfidence(e.target.value)}>
            <option value="">Any</option>
            <option value="high">High - {CONFIDENCE_HELP.high}</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Location
          <select className={select} value={locationMatch} onChange={(e) => setLocationMatch(e.target.value)}>
            <option value="">Any</option>
            <option value="confirmed">Stated on the posting</option>
            <option value="company_only">Company city only</option>
          </select>
        </label>
      </form>

      {error && <p role="alert" className="text-sm text-red-600">Could not load matches: {error}</p>}

      {matches === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : matches.length === 0 ? (
        <EmptyState
          title="No matches yet"
          description="Score the open jobs against your profile, or lower the minimum score. Adding your skills and job preferences on the Profile page makes the scores more useful."
        />
      ) : (
        <ul className="space-y-3">
          {matches.map((match) => (
            <MatchCard key={match.id} match={match} />
          ))}
        </ul>
      )}
    </section>
  );
}
