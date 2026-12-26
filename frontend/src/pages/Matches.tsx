import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiFetch } from "../lib/api";
import type { JobMatch, MatchRunSummary } from "../lib/types";
import { EmptyState } from "../components/EmptyState";
import { MatchCard } from "../components/matching/MatchCard";

const PAGE = 25;

export function Matches() {
  const [matches, setMatches] = useState<JobMatch[] | null>(null);
  const [summary, setSummary] = useState<MatchRunSummary | null>(null);
  const [minScore, setMinScore] = useState(40);
  const [confidence, setConfidence] = useState("");
  const [locationMatch, setLocationMatch] = useState("");
  const [sort, setSort] = useState<"match" | "recent">("match");
  const [showNotInterested, setShowNotInterested] = useState(false);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const search = new URLSearchParams({
      min_score: String(minScore),
      limit: String(PAGE),
      sort,
    });
    if (confidence) search.set("confidence", confidence);
    if (locationMatch) search.set("location_match", locationMatch);
    if (showNotInterested) search.set("include_not_interested", "true");
    try {
      setMatches(await apiFetch<JobMatch[]>(`/matching/matches?${search.toString()}`));
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [minScore, confidence, locationMatch, sort, showNotInterested]);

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

  async function setNotInterested(jobId: string, value: boolean) {
    await apiFetch(`/matching/not-interested/${jobId}`, { method: value ? "POST" : "DELETE" });
    await load();
  }

  const select = "mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-sm";

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Matches</h1>
          <p className="max-w-2xl text-sm text-slate-600">
            Open jobs scored against the profile details you have confirmed and your job preferences.
            Every reason points at something written on your profile or in the posting. A score is how
            well a posting lines up with your profile &mdash; <strong>not</strong> a chance of being
            selected.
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
        <div className="space-y-1 rounded border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
          <p>
            Scored {summary.jobs_scored} of {summary.jobs_considered} open jobs in {summary.seconds}s
            ({summary.jobs_filtered_out} ruled out by your filters). Confidence:{" "}
            {summary.confidence.high} high, {summary.confidence.medium} medium, {summary.confidence.low} low.
          </p>
          <p className="text-xs text-slate-500">
            {summary.shortlisted} shortlisted for a full read &mdash; {summary.read_by_llm} read by AI,{" "}
            {summary.read_from_cache} from cache, {summary.read_by_code} by code.{" "}
            {summary.jobs_embedded} job{summary.jobs_embedded === 1 ? "" : "s"} newly compared with{" "}
            {summary.embedding_model}.
          </p>
          {summary.budget_stopped && (
            <p className="text-amber-700">
              The daily AI budget ran out, so some postings were read by code alone. Scores for those are
              based on less, and say so.
            </p>
          )}
          {summary.location_match.company_only > 0 && (
            <p className="text-amber-700">
              {summary.location_match.company_only} are at a company in a city you want, but their posting
              did not mention a location, so they count as a partial location match only.
            </p>
          )}
        </div>
      )}

      <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" onSubmit={(e) => e.preventDefault()}
            aria-label="Filter matches">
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
          Sort by
          <select className={select} value={sort} onChange={(e) => setSort(e.target.value as "match" | "recent")}>
            <option value="match">Best match</option>
            <option value="recent">Most recently scored</option>
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Confidence
          <select className={select} value={confidence} onChange={(e) => setConfidence(e.target.value)}>
            <option value="">Any</option>
            <option value="high">High</option>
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
        <label className="flex items-center gap-2 text-sm text-slate-700 sm:col-span-2">
          <input type="checkbox" checked={showNotInterested}
                 onChange={(e) => setShowNotInterested(e.target.checked)} />
          Include jobs marked not interested
        </label>
      </form>

      {error && <p role="alert" className="text-sm text-red-600">Could not load matches: {error}</p>}

      {matches === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : matches.length === 0 ? (
        <EmptyState
          title="No matches yet"
          description="Score the open jobs against your profile, or lower the minimum score. Matching uses only the profile details you have confirmed, so confirming your resume details and saving job preferences makes the scores far more useful."
          action={
            <Link className="text-blue-700 hover:underline" to="/profile">
              Go to your profile
            </Link>
          }
        />
      ) : (
        <ul className="space-y-3">
          {matches.map((match) => (
            <MatchCard key={match.id} match={match} onNotInterested={setNotInterested} />
          ))}
        </ul>
      )}
    </section>
  );
}
