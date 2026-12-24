import { useEffect, useState, type FormEvent } from "react";
import { apiFetch } from "../../lib/api";
import type { ExperienceLevel, JobPreferences, JobType, WorkMode } from "../../lib/types";
import { inputClass } from "./ItemForm";

const WORK_MODES: { value: WorkMode; label: string }[] = [
  { value: "onsite", label: "On-site" },
  { value: "hybrid", label: "Hybrid" },
  { value: "remote", label: "Remote" },
];
const JOB_TYPES: { value: JobType; label: string }[] = [
  { value: "full_time", label: "Full-time" },
  { value: "internship", label: "Internship" },
  { value: "part_time", label: "Part-time" },
  { value: "contract", label: "Contract" },
  { value: "apprenticeship", label: "Apprenticeship" },
];
const LEVELS: { value: ExperienceLevel; label: string }[] = [
  { value: "fresher", label: "Fresher" },
  { value: "0-1", label: "0-1 years" },
  { value: "1-3", label: "1-3 years" },
  { value: "3-5", label: "3-5 years" },
  { value: "5+", label: "5+ years" },
];

const EMPTY: JobPreferences = {
  roles: [], locations: [], work_modes: [], job_types: [], experience_level: null,
  expected_salary_min: null, expected_salary_max: null, salary_currency: "INR", salary_period: "yearly",
};

const splitList = (value: string) => value.split(",").map((v) => v.trim()).filter(Boolean);

export function PreferencesForm() {
  const [prefs, setPrefs] = useState<JobPreferences>(EMPTY);
  const [roles, setRoles] = useState("");
  const [locations, setLocations] = useState("");
  const [salaryMin, setSalaryMin] = useState("");
  const [salaryMax, setSalaryMax] = useState("");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  // Inputs appear only after the saved values arrive, so a late response
  // can never overwrite what the user has already typed.
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    apiFetch<JobPreferences | null>("/profiles/me/preferences")
      .then((data) => {
        const value = data ?? EMPTY;
        setPrefs(value);
        setRoles(value.roles.join(", "));
        setLocations(value.locations.join(", "));
        setSalaryMin(value.expected_salary_min?.toString() ?? "");
        setSalaryMax(value.expected_salary_max?.toString() ?? "");
        setLoaded(true);
      })
      .catch((err: Error) => setMessage({ ok: false, text: `Could not load your preferences: ${err.message}` }));
  }, []);

  function toggle<T extends string>(list: T[], value: T): T[] {
    return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    const min = salaryMin.replace(/[,\s]/g, "");
    const max = salaryMax.replace(/[,\s]/g, "");
    if ((min && !/^\d+$/.test(min)) || (max && !/^\d+$/.test(max))) {
      setMessage({ ok: false, text: "Salary must be a whole number in rupees." });
      return;
    }
    if (min && max && Number(min) > Number(max)) {
      setMessage({ ok: false, text: "Minimum salary can't be more than maximum." });
      return;
    }
    setSaving(true);
    setMessage(null);
    try {
      const saved = await apiFetch<JobPreferences>("/profiles/me/preferences", {
        method: "PUT",
        body: JSON.stringify({
          ...prefs,
          roles: splitList(roles),
          locations: splitList(locations),
          expected_salary_min: min ? Number(min) : null,
          expected_salary_max: max ? Number(max) : null,
        }),
      });
      setPrefs(saved);
      setRoles(saved.roles.join(", "));
      setLocations(saved.locations.join(", "));
      setMessage({ ok: true, text: "Preferences saved." });
    } catch (err) {
      setMessage({ ok: false, text: (err as Error).message });
    } finally {
      setSaving(false);
    }
  }

  if (!loaded) {
    return (
      <section className="rounded-lg border border-slate-200 bg-white p-4" aria-label="Job preferences">
        <h2 className="text-lg font-semibold text-slate-900">Job preferences</h2>
        <p className={`mt-2 text-sm ${message ? "text-red-600" : "text-slate-500"}`}>{message?.text ?? "Loading..."}</p>
      </section>
    );
  }

  const chip = (active: boolean) =>
    `rounded-full border px-3 py-1 text-sm ${active ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 text-slate-700"}`;

  return (
    <form onSubmit={(e) => void save(e)} className="space-y-4 rounded-lg border border-slate-200 bg-white p-4" aria-label="Job preferences">
      <h2 className="text-lg font-semibold text-slate-900">Job preferences</h2>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor="pref-roles" className="block text-sm font-medium text-slate-700">Roles you want</label>
          <input id="pref-roles" value={roles} onChange={(e) => setRoles(e.target.value)} placeholder="e.g. Backend Developer, Data Analyst" className={inputClass} />
        </div>
        <div>
          <label htmlFor="pref-locations" className="block text-sm font-medium text-slate-700">Preferred locations</label>
          <input id="pref-locations" value={locations} onChange={(e) => setLocations(e.target.value)} placeholder="e.g. Pune, Bengaluru, Remote" className={inputClass} />
        </div>
      </div>
      <fieldset>
        <legend className="text-sm font-medium text-slate-700">Work mode</legend>
        <div className="mt-1 flex flex-wrap gap-2">
          {WORK_MODES.map((mode) => (
            <button type="button" key={mode.value} aria-pressed={prefs.work_modes.includes(mode.value)}
              onClick={() => setPrefs({ ...prefs, work_modes: toggle(prefs.work_modes, mode.value) })}
              className={chip(prefs.work_modes.includes(mode.value))}>
              {mode.label}
            </button>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="text-sm font-medium text-slate-700">Job type</legend>
        <div className="mt-1 flex flex-wrap gap-2">
          {JOB_TYPES.map((type) => (
            <button type="button" key={type.value} aria-pressed={prefs.job_types.includes(type.value)}
              onClick={() => setPrefs({ ...prefs, job_types: toggle(prefs.job_types, type.value) })}
              className={chip(prefs.job_types.includes(type.value))}>
              {type.label}
            </button>
          ))}
        </div>
      </fieldset>
      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <label htmlFor="pref-level" className="block text-sm font-medium text-slate-700">Experience level</label>
          <select id="pref-level" value={prefs.experience_level ?? ""}
            onChange={(e) => setPrefs({ ...prefs, experience_level: (e.target.value || null) as ExperienceLevel | null })}
            className={inputClass}>
            <option value="">Not set</option>
            {LEVELS.map((level) => <option key={level.value} value={level.value}>{level.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="pref-salary-min" className="block text-sm font-medium text-slate-700">Expected salary from (₹)</label>
          <input id="pref-salary-min" inputMode="numeric" value={salaryMin} onChange={(e) => setSalaryMin(e.target.value)} placeholder="e.g. 400000" className={inputClass} />
        </div>
        <div>
          <label htmlFor="pref-salary-max" className="block text-sm font-medium text-slate-700">to (₹)</label>
          <input id="pref-salary-max" inputMode="numeric" value={salaryMax} onChange={(e) => setSalaryMax(e.target.value)} placeholder="e.g. 700000" className={inputClass} />
        </div>
      </div>
      <div>
        <label htmlFor="pref-period" className="block text-sm font-medium text-slate-700">Salary is per</label>
        <select id="pref-period" value={prefs.salary_period}
          onChange={(e) => setPrefs({ ...prefs, salary_period: e.target.value as "yearly" | "monthly" })}
          className={`${inputClass} sm:w-48`}>
          <option value="yearly">Year</option>
          <option value="monthly">Month</option>
        </select>
      </div>
      {message && <p className={`text-sm ${message.ok ? "text-emerald-700" : "text-red-600"}`}>{message.text}</p>}
      <button type="submit" disabled={saving} className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
        {saving ? "Saving..." : "Save preferences"}
      </button>
    </form>
  );
}
