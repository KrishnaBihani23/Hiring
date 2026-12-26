import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
import type { Company, DiscoveryOptions } from "../lib/types";
import { CompanyCard } from "../components/companies/CompanyCard";
import { DiscoveryPanel } from "../components/companies/DiscoveryPanel";
import { EmptyState } from "../components/EmptyState";

interface Filters {
  city: string;
  area: string;
  industry: string;
  size: string;
  q: string;
  withHrEmail: boolean;
  includeTraining: boolean;
}

const EMPTY: Filters = { city: "", area: "", industry: "", size: "", q: "", withHrEmail: false, includeTraining: false };
const FEW_RESULTS = 5;
const SIZE_OPTIONS = [
  { value: "small", label: "Small (1-50)" },
  { value: "medium", label: "Medium (51-500)" },
  { value: "large", label: "Large (500+)" },
  { value: "unconfirmed", label: "Size not confirmed" },
];

export function Companies() {
  const [filters, setFilters] = useState<Filters>(EMPTY);
  const [companies, setCompanies] = useState<Company[] | null>(null);
  const [options, setOptions] = useState<DiscoveryOptions | null>(null);
  const [knownAreas, setKnownAreas] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    apiFetch<DiscoveryOptions>("/discovery/options").then(setOptions).catch(() => setOptions(null));
    apiFetch<{ areas: string[] }>("/companies/filters").then((f) => setKnownAreas(f.areas)).catch(() => undefined);
  }, [reload]);

  useEffect(() => {
    const params = new URLSearchParams();
    if (filters.city) params.set("city", filters.city);
    if (filters.area) params.set("area", filters.area);
    if (filters.industry) params.set("industry", filters.industry);
    if (filters.size) params.set("size", filters.size);
    if (filters.q.trim()) params.set("q", filters.q.trim());
    if (filters.withHrEmail) params.set("with_hr_email", "true");
    if (filters.includeTraining) params.set("include_training", "true");
    let cancelled = false;
    const timer = window.setTimeout(() => {
      apiFetch<Company[]>(`/companies?${params.toString()}`)
        .then((list) => {
          if (!cancelled) {
            setCompanies(list);
            setError(null);
          }
        })
        .catch((err: Error) => !cancelled && setError(err.message));
    }, 250);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [filters, reload]);

  const refresh = useCallback(() => setReload((n) => n + 1), []);
  const set = (key: keyof Filters, value: string | boolean) => setFilters((f) => ({ ...f, [key]: value }));
  const areas = Array.from(new Set([...(options?.areas ?? []), ...knownAreas])).sort();
  const select = "mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5 text-sm";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">Companies</h1>
        <p className="text-sm text-slate-600">
          Companies with an office in Pune, confirmed on their own websites. Contacts are only those the company
          publishes for business or hiring. Training institutes are hidden unless you ask for them.
        </p>
      </div>

      <form className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6" onSubmit={(e) => e.preventDefault()} aria-label="Filter companies">
        <label className="text-xs font-medium text-slate-600">
          City
          <select className={select} value={filters.city} onChange={(e) => set("city", e.target.value)}>
            <option value="">All</option>
            <option value="Pune">Pune</option>
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Area
          <select className={select} value={filters.area} onChange={(e) => set("area", e.target.value)}>
            <option value="">All areas</option>
            {areas.map((a) => <option key={a} value={a}>{a}</option>)}
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Industry
          <select className={select} value={filters.industry} onChange={(e) => set("industry", e.target.value)}>
            <option value="">All industries</option>
            {(options?.industries ?? []).map((i) => <option key={i.key} value={i.key}>{i.label}</option>)}
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Size
          <select className={select} value={filters.size} onChange={(e) => set("size", e.target.value)}>
            <option value="">All sizes</option>
            {SIZE_OPTIONS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          Name
          <input className={select} value={filters.q} onChange={(e) => set("q", e.target.value)} placeholder="Search by name" />
        </label>
        <div className="flex flex-col justify-end gap-1 pb-1 text-sm text-slate-700">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={filters.withHrEmail} onChange={(e) => set("withHrEmail", e.target.checked)} />
            Has an HR email
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={filters.includeTraining}
              onChange={(e) => set("includeTraining", e.target.checked)} />
            Show training institutes
          </label>
        </div>
      </form>

      {error && <p role="alert" className="text-sm text-red-600">Could not load companies: {error}</p>}

      {companies === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : (
        <>
          <p className="text-sm text-slate-600" aria-live="polite">
            {companies.length} compan{companies.length === 1 ? "y" : "ies"}
          </p>
          {companies.length === 0 ? (
            <EmptyState title="No companies match" description="Try other filters, or find more companies below." />
          ) : (
            <ul className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              {companies.map((company) => <CompanyCard key={company.id} company={company} />)}
            </ul>
          )}
          {options && companies.length < FEW_RESULTS && (
            <DiscoveryPanel options={options} initialArea={filters.area} initialIndustry={filters.industry} onFinished={refresh} />
          )}
        </>
      )}
    </div>
  );
}
