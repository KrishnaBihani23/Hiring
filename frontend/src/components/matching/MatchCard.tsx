import { useState } from "react";
import type { JobMatch } from "../../lib/types";

const CONFIDENCE_STYLE: Record<string, string> = {
  high: "bg-emerald-100 text-emerald-800",
  medium: "bg-amber-100 text-amber-800",
  low: "bg-slate-200 text-slate-700",
};

const ROLE_FAMILY_LABEL: Record<string, string> = {
  ai_ml: "AI / ML", data: "Data", backend: "Backend", frontend: "Frontend",
  full_stack: "Full stack", mobile: "Mobile", qa: "QA", devops: "DevOps",
  support: "Support", design: "Design", product: "Product", sales: "Sales",
  marketing: "Marketing", hr: "HR", finance: "Finance", operations: "Operations",
  other: "Other", unknown: "Not classified",
};

const PART_LABEL: Record<string, string> = {
  required_skills: "Skills it asks for",
  role: "Kind of work",
  experience: "Experience",
  semantic: "How close the work is",
  location: "Location and work mode",
  education: "Education and job type",
};

function scoreColour(score: number | null): string {
  if (score === null) return "text-slate-400";
  if (score >= 75) return "text-emerald-700";
  if (score >= 50) return "text-amber-700";
  return "text-slate-600";
}

interface Props {
  match: JobMatch;
  onNotInterested?: (jobId: string, value: boolean) => void;
}

export function MatchCard({ match, onNotInterested }: Props) {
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
          {match.role_family && match.role_fit !== "unknown" && (
            <span
              className={`mb-1 block rounded px-2 py-0.5 text-xs ${
                match.role_fit === "exact"
                  ? "bg-emerald-100 text-emerald-800"
                  : match.role_fit === "related"
                    ? "bg-sky-100 text-sky-800"
                    : "bg-slate-200 text-slate-700"
              }`}
              data-testid="match-role-family"
            >
              {ROLE_FAMILY_LABEL[match.role_family] ?? match.role_family}
              {match.role_fit === "related" && " (related)"}
            </span>
          )}
          <p className={`text-2xl font-semibold ${scoreColour(match.score)}`} title={match.score_meaning}>
            {match.score ?? "-"}
          </p>
          <span className={`rounded px-2 py-0.5 text-xs ${CONFIDENCE_STYLE[match.confidence]}`}>
            {match.confidence} confidence
          </span>
        </div>
      </div>

      {match.summary && <p className="mt-2 text-sm text-slate-700">{match.summary}</p>}

      <div className="mt-2 flex flex-wrap gap-1 text-xs">
        {match.matching_skills.slice(0, 8).map((skill) => (
          <span key={skill.name} className="rounded bg-emerald-100 px-2 py-0.5 text-emerald-800"
                title={skill.source_text ?? ""}>
            {skill.name}
          </span>
        ))}
        {match.missing_skills.slice(0, 6).map((skill) => (
          <span key={skill.name} className="rounded bg-slate-100 px-2 py-0.5 text-slate-600"
                title={skill.source_text ?? ""}>
            {skill.name} (missing)
          </span>
        ))}
        {match.related_skills.slice(0, 4).map((skill) => (
          <span key={`r-${skill.name}`} className="rounded bg-sky-100 px-2 py-0.5 text-sky-800"
                data-testid="related-skill"
                title={`You have ${skill.you_have.join(", ")}, which is related but not the same`}>
            {skill.name}: related to {skill.you_have.join(", ")}
          </span>
        ))}
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-3 text-sm">
        <button type="button" className="text-blue-700 hover:underline" aria-expanded={open}
                onClick={() => setOpen((v) => !v)}>
          {open ? "Hide why" : "Why this score"}
        </button>
        {job?.apply_url && (
          <a className="text-blue-700 hover:underline" href={job.apply_url} target="_blank"
             rel="noreferrer noopener">
            Open the job posting
          </a>
        )}
        <a className="text-blue-700 hover:underline" href={`/documents?job=${match.job_id}`}>
          Tailor documents
        </a>
        {onNotInterested && (
          <button type="button" className="text-slate-500 hover:underline"
                  onClick={() => onNotInterested(match.job_id, !match.not_interested)}>
            {match.not_interested ? "Interested again" : "Not interested"}
          </button>
        )}
      </div>

      {open && (
        <div className="mt-3 space-y-3 border-t border-slate-100 pt-3 text-sm">
          <ul className="space-y-1">
            {match.reasons.map((reason) => (
              <li key={reason.part} className="flex flex-wrap gap-x-2 text-slate-700">
                <span className="font-medium">{PART_LABEL[reason.part] ?? reason.part}</span>
                <span className="text-slate-400">
                  (weight {match.weights[reason.part] ?? "-"})
                </span>
                <span>{reason.detail}</span>
                <span className={scoreColour(reason.score === null ? null : reason.score * 100)}>
                  {reason.score === null ? "not counted" : `${Math.round(reason.score * 100)}%`}
                </span>
              </li>
            ))}
          </ul>

          {match.experience_fit && (
            <p className="text-slate-700">
              <span className="font-medium">Experience fit:</span> {match.experience_fit}
            </p>
          )}
          {match.location_fit && (
            <p className="text-slate-700">
              <span className="font-medium">Location fit:</span> {match.location_fit}
            </p>
          )}

          {match.matching_skills.length > 0 && (
            <div>
              <p className="font-medium text-slate-700">Where each matched skill comes from</p>
              <ul className="list-inside list-disc text-slate-600">
                {match.matching_skills.map((skill) => (
                  <li key={skill.name}>
                    <span className="font-medium">{skill.name}</span>
                    {skill.as_written && skill.as_written !== skill.name && ` (on your profile as "${skill.as_written}")`}
                    {skill.source_text && <> &mdash; the posting says: &ldquo;{skill.source_text}&rdquo;</>}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {match.related_skills.length > 0 && (
            <div>
              <p className="font-medium text-slate-700">Related, not the same</p>
              <ul className="list-inside list-disc text-slate-600">
                {match.related_skills.map((skill) => (
                  <li key={skill.name}>
                    It asks for <span className="font-medium">{skill.name}</span>; you have{" "}
                    {skill.you_have.join(", ")}. This is not counted as having {skill.name}.
                  </li>
                ))}
              </ul>
            </div>
          )}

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

          <p className="text-xs text-slate-500">
            {match.score_meaning}
            {match.embedding_model && <> Compared with {match.embedding_model}.</>}
          </p>
        </div>
      )}
    </li>
  );
}
