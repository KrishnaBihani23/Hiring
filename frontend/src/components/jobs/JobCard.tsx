import { useState } from "react";
import { apiFetch } from "../../lib/api";
import { formatDate } from "../../lib/format";
import { linkedInRecruiterSearchUrl } from "../../lib/linkedin";
import type { Job } from "../../lib/types";

const CITY_LABEL: Record<string, string> = { pune: "Pune", bengaluru: "Bengaluru", remote_india: "Remote (India)" };
const SOURCE_LABEL: Record<string, string> = {
  greenhouse: "Greenhouse",
  lever: "Lever",
  ashby: "Ashby",
  schema_org: "Company website",
  user_pasted: "Pasted by you",
};

interface JobCardProps {
  job: Job;
  onToggleSave: (job: Job) => Promise<void>;
  onDelete: (job: Job) => Promise<void>;
}

export function JobCard({ job, onToggleSave, onDelete }: JobCardProps) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const link = job.apply_url || job.job_url;
  const [askedApply, setAskedApply] = useState(false);
  const [tracked, setTracked] = useState<string | null>(null);

  async function track(status: "applied" | "saved") {
    try {
      const existing = await apiFetch<{ id: string } | null>(`/applications/for-job/${job.id}`);
      if (existing) {
        await apiFetch(`/applications/${existing.id}`, {
          method: "PATCH", body: JSON.stringify({ status }),
        });
        setTracked(status === "applied" ? "Marked as applied." : "Kept in your tracker.");
      } else {
        await apiFetch("/applications", {
          method: "POST", body: JSON.stringify({ job_id: job.id, status }),
        });
        setTracked(status === "applied" ? "Added as applied." : "Added to your tracker.");
      }
    } catch (err) {
      setTracked((err as Error).message);
    } finally {
      setAskedApply(false);
    }
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    try {
      await action();
    } finally {
      setBusy(false);
    }
  }

  return (
    <li data-testid="job-card" className="space-y-2 rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="font-medium text-slate-900">
            <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} className="text-left hover:underline">
              {job.title}
            </button>
          </h3>
          <p className="text-sm text-slate-600">
            {job.company_name ?? "Unknown company"}
            {job.location_confirmed ? (
              <>
                {job.cities.length > 0 && <> · {job.cities.map((c) => CITY_LABEL[c] ?? c).join(", ")}</>}
                {job.location && <span className="text-slate-400"> ({job.location})</span>}
              </>
            ) : (
              /* The posting named no location: say so rather than show a city
                 the job was never confirmed to be in. */
              job.location_label && (
                <>
                  {" · "}
                  <span className="text-amber-700" data-testid="job-location-unconfirmed">
                    {job.location_label}
                  </span>
                </>
              )
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1 text-xs">
          {job.match_score !== null && (
            <a
              href="/matches"
              className="rounded bg-blue-100 px-2 py-0.5 font-medium text-blue-800"
              title="How well this posting lines up with your profile. Not a chance of being selected."
              data-testid="job-match-score"
            >
              Match {Math.round(job.match_score)}
            </a>
          )}
          {job.status === "closed" && <span className="rounded bg-slate-200 px-2 py-0.5 text-slate-700">Closed</span>}
          {job.experience_level === "internship" && (
            <span className="rounded bg-emerald-100 px-2 py-0.5 text-emerald-800" title={job.experience_evidence ?? ""}>Internship</span>
          )}
          {job.experience_level === "fresher" && (
            <span className="rounded bg-blue-100 px-2 py-0.5 text-blue-800" title={job.experience_evidence ?? ""}>Fresher</span>
          )}
          <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-600">{SOURCE_LABEL[job.source] ?? job.source}</span>
        </div>
      </div>

      <p className="text-xs text-slate-500">
        {job.posted_at && <>Posted {formatDate(job.posted_at)} · </>}
        {job.is_mine ? <>Added {formatDate(job.first_seen_at)}</> : <>Last checked {formatDate(job.last_checked_at)}</>}
      </p>

      {askedApply && (
        <div className="mt-2 flex flex-wrap items-center gap-2 rounded border border-blue-200 bg-blue-50 p-2 text-sm"
             data-testid="did-you-apply">
          <span className="text-slate-800">Did you apply?</span>
          <button type="button" className="rounded bg-blue-700 px-2 py-1 text-xs font-medium text-white"
                  onClick={() => void track("applied")}>
            Yes, mark as applied
          </button>
          <button type="button" className="text-xs text-slate-600 hover:underline"
                  onClick={() => setAskedApply(false)}>
            Not yet
          </button>
        </div>
      )}
      {tracked && <p className="mt-2 text-xs text-emerald-700">{tracked}</p>}

      {open && (
        <div className="space-y-2">
          {job.experience_evidence && (
            <p className="text-xs text-slate-500">
              Marked {job.experience_level} because the job says: "{job.experience_evidence}"
            </p>
          )}
          {job.description ? (
            <div className="max-h-96 overflow-y-auto whitespace-pre-line rounded bg-slate-50 p-3 text-sm text-slate-700">
              {job.description}
            </div>
          ) : (
            <p className="text-sm text-slate-500">No description. Open the original posting.</p>
          )}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <button type="button" onClick={() => setOpen((v) => !v)} className="text-slate-700 hover:underline">
          {open ? "Hide details" : "Details"}
        </button>
        {link && (
          <a
            href={link}
            target="_blank"
            rel="noreferrer noopener"
            className="font-medium text-blue-700 hover:underline"
            /* Opening the posting never changes the tracker. It only asks. */
            onClick={() => setAskedApply(true)}
          >
            {job.is_mine ? "Open your link" : "Apply on the original site"}
          </a>
        )}
        <a href={`/documents?job=${job.id}`} className="text-blue-700 hover:underline">
          Tailor documents
        </a>
        <button type="button" className="text-slate-700 hover:underline"
                onClick={() => void track("saved")}>
          Track
        </button>
        <button type="button" disabled={busy} onClick={() => void run(() => onToggleSave(job))}
          aria-pressed={job.is_saved} className="text-slate-700 hover:underline disabled:opacity-50">
          {job.is_saved ? "Saved ✓" : "Save"}
        </button>
        {job.company_name && !job.is_mine && (
          <a href={linkedInRecruiterSearchUrl(job.company_name)} target="_blank" rel="noreferrer noopener"
            className="text-slate-700 hover:underline">
            Recruiters on LinkedIn
          </a>
        )}
        {job.is_mine && (
          <button type="button" disabled={busy} onClick={() => void run(() => onDelete(job))}
            className="text-red-700 hover:underline disabled:opacity-50">
            Delete
          </button>
        )}
      </div>
    </li>
  );
}
