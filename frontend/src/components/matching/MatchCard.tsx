import { useState } from "react";
import type { JobMatch } from "../../lib/types";

const CONFIDENCE_STYLE: Record<string, string> = {
  high: "bg-emerald-100 text-emerald-800",
  medium: "bg-amber-100 text-amber-800",
  low: "bg-slate-200 text-slate-700",
};

const PART_LABEL: Record<string, string> = {
  skills: "Skills",
  role: "Role",
  location: "Location",
  experience: "Experience",
  job_type: "Job type",
};

function scoreColour(score: number | null): string {
  if (score === null) return "text-slate-400";
  if (score >= 75) return "text-emerald-700";
  if (score >= 50) return "text-amber-700";
  return "text-slate-600";
}

export function MatchCard({ match }: { match: JobMatch }) {
  const [open, setOpen] = useState(false);
  const job = match.job;
  const partial = match.location_match === "company_only";

  return (
    <li className="rounded-lg border border-slate-200 bg-white p-4" data-testid="match-card">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="truncate font-medium text-slate-900">{job?.title ?? "Job"}</h3>
          <p className="text-sm text-slate-600">
            {job?.company_name ?? "Unknown company"}
            {/* A posting with no stated location says so here; the city from the
                company record is never shown as the job's own location. */}
            {partial ? (
              <>
                {" \u00b7 "}
                <span className="text-amber-700" data-testid="match-location-unconfirmed">
                  {job?.cities?.includes("pune")
                    ? "Pune company, job location not mentioned"
                    : "Location not mentioned"}
                </span>
              </>
            ) : (
              job?.location && <> {"\u00b7"} {job.location}</>
            )}
          </p>
        </div>
        <div className="shrink-0 text-right">
          <p className={`text-2xl font-semibold ${scoreColour(match.score)}`}>{match.score ?? "-"}</p>
          <span className={`rounded px-2 py-0.5 text-xs ${CONFIDENCE_STYLE[match.confidence]}`}>
            {match.confidence} confidence
          </span>
        </div>
      </div>

      <button
        type="button"
        className="mt-3 text-sm text-blue-700 hover:underline"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? "Hide why" : "Why this score"}
      </button>

      {open && (
        <div className="mt-3 space-y-3 border-t border-slate-100 pt-3 text-sm">
          <ul className="space-y-1">
            {match.reasons.map((reason) => (
              <li key={reason.part} className="flex flex-wrap gap-x-2 text-slate-700">
                <span className="font-medium">{PART_LABEL[reason.part] ?? reason.part}:</span>
                <span>{reason.detail}</span>
                {reason.evidence.length > 0 && (
                  <span className="text-slate-500">({reason.evidence.join(", ")})</span>
                )}
                <span className={scoreColour(reason.score === null ? null : reason.score * 100)}>
                  {reason.score === null ? "not counted" : `${Math.round(reason.score * 100)}%`}
                </span>
              </li>
            ))}
          </ul>
          {match.missing_information.length > 0 && (
            <div>
              <p className="font-medium text-slate-700">Not mentioned in this posting</p>
              <ul className="list-inside list-disc text-slate-600">
                {match.missing_information.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
              <p className="mt-1 text-xs text-slate-500">
                These parts were left out of the score rather than counted against the job, and they lower the
                confidence.
              </p>
            </div>
          )}
          {job?.apply_url && (
            <a
              className="inline-block text-blue-700 hover:underline"
              href={job.apply_url}
              target="_blank"
              rel="noreferrer noopener"
            >
              Open the job posting
            </a>
          )}
        </div>
      )}
    </li>
  );
}
