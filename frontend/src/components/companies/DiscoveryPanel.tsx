import { useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";
import type { DiscoveryOptions, DiscoveryRun } from "../../lib/types";
import { formatDate } from "../../lib/format";

interface DiscoveryPanelProps {
  options: DiscoveryOptions;
  initialArea: string;
  initialIndustry: string;
  onFinished: () => void;
}

const STATUS_TEXT: Record<DiscoveryRun["status"], string> = {
  queued: "Waiting to start",
  running: "Searching",
  completed: "Done",
  failed: "Stopped",
};

function toggle(list: string[], value: string): string[] {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

export function DiscoveryPanel({ options, initialArea, initialIndustry, onFinished }: DiscoveryPanelProps) {
  const [areas, setAreas] = useState<string[]>(initialArea && options.areas.includes(initialArea) ? [initialArea] : []);
  const [industries, setIndustries] = useState<string[]>(
    initialIndustry && options.industries.some((i) => i.key === initialIndustry) ? [initialIndustry] : [],
  );
  const [sizes, setSizes] = useState<string[]>([]);
  const [runs, setRuns] = useState<DiscoveryRun[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const active = runs.some((r) => r.status === "queued" || r.status === "running");

  useEffect(() => {
    let cancelled = false;
    const load = () =>
      apiFetch<DiscoveryRun[]>("/discovery/runs")
        .then((list) => {
          if (cancelled) return;
          setRuns((previous) => {
            const finishedNow = list.some(
              (r) => r.status === "completed" && previous.some((p) => p.id === r.id && p.status !== "completed"),
            );
            if (finishedNow) onFinished();
            return list;
          });
        })
        .catch((err: Error) => !cancelled && setError(err.message));
    void load();
    const timer = active ? window.setInterval(load, 4000) : undefined;
    return () => {
      cancelled = true;
      if (timer) window.clearInterval(timer);
    };
  }, [active, onFinished]);

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const run = await apiFetch<DiscoveryRun>("/discovery/runs", {
        method: "POST",
        body: JSON.stringify({ areas, industries, sizes }),
      });
      setRuns((list) => [run, ...list]);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function retry(id: string) {
    setError(null);
    try {
      const run = await apiFetch<DiscoveryRun>(`/discovery/runs/${id}/retry`, { method: "POST" });
      setRuns((list) => list.map((r) => (r.id === id ? run : r)));
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const chip = (selected: boolean) =>
    `rounded-full border px-3 py-1 text-xs ${selected ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 text-slate-700"}`;

  return (
    <section aria-labelledby="discover-heading" className="space-y-3 rounded-lg border border-blue-200 bg-blue-50 p-4">
      <h2 id="discover-heading" className="font-medium text-slate-900">Find more companies</h2>
      {!options.search_available ? (
        <p className="text-sm text-slate-600">Company search is not set up yet, so new companies cannot be found right now.</p>
      ) : (
        <>
          <p className="text-sm text-slate-600">
            We search the web for small and medium companies in {options.city}, then read each company's own website
            to confirm its Pune office and published contacts. This takes a few minutes. You can start{" "}
            {options.runs_per_day} searches a day.
          </p>
          <fieldset>
            <legend className="text-xs font-medium text-slate-600">Areas (none = all)</legend>
            <div className="mt-1 flex flex-wrap gap-2">
              {options.areas.map((a) => (
                <button key={a} type="button" aria-pressed={areas.includes(a)} className={chip(areas.includes(a))}
                  onClick={() => setAreas((l) => toggle(l, a))}>{a}</button>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="text-xs font-medium text-slate-600">Industries (none = common tech industries)</legend>
            <div className="mt-1 flex flex-wrap gap-2">
              {options.industries.map((i) => (
                <button key={i.key} type="button" aria-pressed={industries.includes(i.key)} className={chip(industries.includes(i.key))}
                  onClick={() => setIndustries((l) => toggle(l, i.key))}>{i.label}</button>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="text-xs font-medium text-slate-600">Size (none = all small and medium)</legend>
            <div className="mt-1 flex flex-wrap gap-2">
              {options.sizes.map((s) => (
                <button key={s.key} type="button" aria-pressed={sizes.includes(s.key)} className={chip(sizes.includes(s.key))}
                  onClick={() => setSizes((l) => toggle(l, s.key))}>{s.label}</button>
              ))}
            </div>
          </fieldset>
          <button type="button" onClick={() => void start()} disabled={busy || active}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
            {active ? "Search in progress..." : "Find more companies"}
          </button>
        </>
      )}
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      {runs.length > 0 && (
        <ul className="space-y-1 text-sm" aria-label="Your company searches">
          {runs.slice(0, 5).map((run) => (
            <li key={run.id} data-testid="discovery-run" className="flex flex-wrap items-center gap-2 text-slate-700">
              <span className="font-medium">{STATUS_TEXT[run.status]}</span>
              <span className="text-slate-500">
                {run.areas.length ? run.areas.join(", ") : "All areas"} · {formatDate(run.created_at)}
                {run.status !== "queued" && ` · ${run.companies_found} companies found (${run.companies_new} new)`}
              </span>
              {run.message && <span className="text-slate-600">{run.message}</span>}
              {run.can_retry && (
                <button type="button" onClick={() => void retry(run.id)} className="text-blue-700 hover:underline">
                  Try again
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
