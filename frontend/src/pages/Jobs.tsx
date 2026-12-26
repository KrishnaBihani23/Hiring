import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiFetch } from "../lib/api";
import { linkedInJobSearchUrl } from "../lib/linkedin";
import type { Company, Job, JobCity, JobCounts } from "../lib/types";
import { EmptyState } from "../components/EmptyState";
import { JobCard } from "../components/jobs/JobCard";
import { PasteJobForm } from "../components/jobs/PasteJobForm";

const PAGE = 50;
const select = "mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm";

export function Jobs() {
  const [params, setParams] = useSearchParams();
  const companyId = params.get("company") ?? "";
  const [q, setQ] = useState("");
  const [city, setCity] = useState<JobCity | "">("");
  const [experience, setExperience] = useState<"" | "fresher" | "internship">("");
  const [source, setSource] = useState("");
  const [savedOnly, setSavedOnly] = useState(false);
  const [showClosed, setShowClosed] = useState(false);
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [company, setCompany] = useState<Company | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [reload, setReload] = useState(0);

  const [counts, setCounts] = useState<JobCounts | null>(null);
  const [sort, setSort] = useState<"newest" | "match">("newest");
  const [minMatch, setMinMatch] = useState(0);
  const [hideNotInterested, setHideNotInterested] = useState(true);

  useEffect(() => {
    if (!companyId) {
      setCompany(null);
      return;
    }
    apiFetch<Company>(`/companies/${companyId}`).then(setCompany).catch(() => setCompany(null));
  }, [companyId]);

  // Counts are kept apart: jobs whose posting named a city, and jobs placed in
  // a city from the company record alone. The two are never added together.
  useEffect(() => {
    apiFetch<JobCounts>("/jobs/counts").then(setCounts).catch(() => setCounts(null));
  }, [reload]);

  function query(offset: number): string {
    const search = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
    if (q.trim()) search.set("q", q.trim());
    if (city) search.set("city", city);
    if (experience) search.set("experience", experience);
    if (source) search.set("source", source);
    if (companyId) search.set("company_id", companyId);
    if (savedOnly) search.set("saved", "true");
    if (showClosed) search.set("status", "all");
    if (sort === "match") search.set("sort", "match");
    if (minMatch > 0) search.set("min_match_score", String(minMatch));
    if (hideNotInterested) search.set("hide_not_interested", "true");
    return `/jobs?${search.toString()}`;
  }

  useEffect(() => {
    let cancelled = false;
    const timer = window.setTimeout(() => {
      apiFetch<Job[]>(query(0))
        .then((list) => {
          if (cancelled) return;
          setJobs(list);
          setHasMore(list.length === PAGE);
          setError(null);
        })
        .catch((err: Error) => !cancelled && setError(err.message));
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, city, experience, source, savedOnly, showClosed, companyId, reload, sort, minMatch, hideNotInterested]);

  async function loadMore() {
    const more = await apiFetch<Job[]>(query(jobs?.length ?? 0));
    setJobs((list) => [...(list ?? []), ...more]);
    setHasMore(more.length === PAGE);
  }

  async function toggleSave(job: Job) {
    await apiFetch(`/jobs/${job.id}/save`, { method: job.is_saved ? "DELETE" : "POST" });
    setJobs((list) => (list ?? []).map((j) => (j.id === job.id ? { ...j, is_saved: !j.is_saved } : j)));
  }

  async function remove(job: Job) {
    if (!window.confirm(`Delete "${job.title}"? This removes the job you pasted.`)) return;
    await apiFetch(`/jobs/${job.id}`, { method: "DELETE" });
    setJobs((list) => (list ?? []).filter((j) => j.id !== job.id));
  }

  const linkedInUrl = linkedInJobSearchUrl({ role: q, city, experience });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Jobs</h1>
          <p className="text-sm text-slate-600">
            From companies' official job boards and careers pages, in Pune, Bengaluru and remote roles open to India.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <a href={linkedInUrl} target="_blank" rel="noreferrer noopener"
            className="rounded-md border border-slate-300 px-4 py-2 text-sm text-slate-800 hover:bg-slate-50">
            Search LinkedIn jobs
          </a>
          <button type="button" onClick={() => setShowForm((v) => !v)}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800">
            {showForm ? "Close" : "Paste a job"}
          </button>
        </div>
      </div>

      {showForm && (
        <PasteJobForm
          onCancel={() => setShowForm(false)}
          onSaved={() => {
            setShowForm(false);
            setSource("user_pasted");
            setReload((n) => n + 1);
          }}
        />
      )}

      {companyId && (
        <p className="text-sm text-slate-700">
          Showing jobs at <strong>{company?.name ?? "this company"}</strong>{" "}
          <button type="button" className="text-blue-700 hover:underline" onClick={() => setParams({})}>Show all companies</button>
        </p>
      )}

      <form className="grid gap-3 sm:grid-cols-3 lg:grid-cols-8" onSubmit={(e) => e.preventDefault()} aria-label="Filter jobs">
        <label className="text-xs font-medium text-slate-600 sm:col-span-2">
          Search
          <input className={select} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Role, skill or company" />
        </label>
        <label className="text-xs font-medium text-slate-600">
          City
          <select className={select} value={city} onChange={(e) => setCity(e.target.value as JobCity | "")}>
            <option value="">All</option>
            <option value="pune">Pune</option>
            <option value="bengaluru">Bengaluru</option>
            <option value="remote_india">Remote (India)</option>
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Experience
          <select className={select} value={experience} onChange={(e) => setExperience(e.target.value as "" | "fresher" | "internship")}>
            <option value="">Any</option>
            <option value="fresher">Fresher</option>
            <option value="internship">Internship</option>
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Source
          <select className={select} value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">All</option>
            <option value="greenhouse">Greenhouse</option>
            <option value="lever">Lever</option>
            <option value="ashby">Ashby</option>
            <option value="schema_org">Company website</option>
            <option value="user_pasted">Pasted by me</option>
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Sort by
          <select className={select} value={sort} onChange={(e) => setSort(e.target.value as "newest" | "match")}>
            <option value="newest">Newest</option>
            <option value="match">Best match</option>
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Minimum match
          <select className={select} value={minMatch} onChange={(e) => setMinMatch(Number(e.target.value))}>
            <option value={0}>Any</option>
            <option value={40}>40+</option>
            <option value={60}>60+</option>
            <option value={80}>80+</option>
          </select>
        </label>
        <div className="flex flex-col justify-end gap-1 pb-1 text-sm text-slate-700">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={savedOnly} onChange={(e) => setSavedOnly(e.target.checked)} /> Saved only
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={hideNotInterested}
                   onChange={(e) => setHideNotInterested(e.target.checked)} /> Hide not interested
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={showClosed} onChange={(e) => setShowClosed(e.target.checked)} /> Include closed
          </label>
        </div>
      </form>

      {city && counts && counts.cities[city] && (
        <p className="text-sm text-slate-600">
          {counts.cities[city].confirmed} open{" "}
          {city === "remote_india" ? "remote (India)" : city === "pune" ? "Pune" : "Bengaluru"} jobs state their
          location.{" "}
          {counts.cities[city].company_only > 0 && (
            <span className="text-amber-700">
              {counts.cities[city].company_only} more are at companies here but their posting did not mention a
              location; they are shown below and are not counted as confirmed.
            </span>
          )}
        </p>
      )}

      {error && <p role="alert" className="text-sm text-red-600">Could not load jobs: {error}</p>}

      {jobs === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : jobs.length === 0 ? (
        <EmptyState
          title="No jobs match"
          description="Try other filters, search LinkedIn with the button above, or paste a job you found."
        />
      ) : (
        <>
          <ul className="space-y-3">
            {jobs.map((job) => (
              <JobCard key={job.id} job={job} onToggleSave={toggleSave} onDelete={remove} />
            ))}
          </ul>
          {hasMore && (
            <button type="button" onClick={() => void loadMore()} className="rounded-md border border-slate-300 px-4 py-2 text-sm">
              Load more
            </button>
          )}
        </>
      )}
    </div>
  );
}
