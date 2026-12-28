import { linkedInJobSearchUrl, linkedInRecruiterSearchUrl } from "../../lib/linkedin";
import type { JobCity } from "../../lib/types";

/** Renders what a tool returned.
 *
 * Every value here comes from a database row the backend sent. Nothing is read
 * from the assistant's text, so it cannot invent a job, a company, an address,
 * a link, a score or a count.
 */
const CITY_LABEL: Record<string, string> = {
  pune: "Pune", bengaluru: "Bengaluru", remote_india: "Remote (India)",
};

const STATUS_LABEL: Record<string, string> = {
  saved: "Saved", preparing: "Preparing", ready_to_apply: "Ready to apply", applied: "Applied",
  assessment: "Assessment", interview: "Interview", offer: "Offer", selected: "Selected",
  rejected: "Rejected", withdrawn: "Withdrawn",
};

function get<T = string>(card: Record<string, unknown>, key: string): T | undefined {
  return card[key] as T | undefined;
}

function cities(card: Record<string, unknown>): string {
  const list = (get<string[]>(card, "cities") ?? []).map((c) => CITY_LABEL[c] ?? c);
  if (list.length === 0) return "";
  return get<boolean>(card, "location_confirmed") === false
    ? `${list.join(", ")} (city from the company, not the posting)`
    : list.join(", ");
}

export function ChatCards({ cards }: { cards: Record<string, unknown>[] }) {
  if (!cards || cards.length === 0) return null;
  return (
    <ul className="mt-2 space-y-2" data-testid="chat-cards">
      {cards.map((card, index) => {
        const type = get(card, "type");
        if (type === "job") {
          const link = get(card, "apply_url") || get(card, "job_url");
          return (
            <li key={index} className="rounded border border-slate-200 bg-white p-2 text-sm"
                data-testid="chat-job-card">
              <p className="font-medium text-slate-900">{get(card, "title")}</p>
              <p className="text-xs text-slate-600">
                {get(card, "company_name") ?? "Unknown company"}
                {cities(card) && ` \u00b7 ${cities(card)}`}
                {get(card, "experience_level") && ` \u00b7 ${get(card, "experience_level")}`}
              </p>
              <div className="mt-1 flex flex-wrap gap-3 text-xs">
                {link && (
                  <a className="text-blue-700 hover:underline" href={String(link)} target="_blank"
                     rel="noreferrer noopener">Open the posting</a>
                )}
                <a className="text-blue-700 hover:underline" href={`/documents?job=${get(card, "id")}`}>
                  Tailor documents
                </a>
              </div>
            </li>
          );
        }
        if (type === "match" || type === "explain") {
          const match = get<Record<string, unknown>>(card, "match") ?? {};
          const job = get<Record<string, unknown>>(card, "job") ?? {};
          const reasons = (match.reasons as { part: string; detail: string }[] | undefined) ?? [];
          return (
            <li key={index} className="rounded border border-slate-200 bg-white p-2 text-sm"
                data-testid="chat-match-card">
              <div className="flex items-start justify-between gap-2">
                <p className="font-medium text-slate-900">{String(job.title ?? "Job")}</p>
                <span className="text-sm font-semibold text-blue-800">{String(match.score ?? "-")}</span>
              </div>
              <p className="text-xs text-slate-600">
                {String(job.company_name ?? "Unknown company")} &middot; {String(match.confidence)} confidence
              </p>
              {typeof match.summary === "string" && (
                <p className="mt-1 text-xs text-slate-700">{match.summary}</p>
              )}
              {type === "explain" && reasons.length > 0 && (
                <ul className="mt-1 list-inside list-disc text-xs text-slate-600">
                  {reasons.map((r) => <li key={r.part}>{r.detail}</li>)}
                </ul>
              )}
              <p className="mt-1 text-xs text-slate-400">
                A score is how well the posting lines up with your profile, not a chance of being selected.
              </p>
            </li>
          );
        }
        if (type === "company") {
          const contacts = get<Record<string, string>[]>(card, "contacts") ?? [];
          const hr = contacts.filter((c) => c.contact_type === "email" && c.purpose === "hiring");
          const general = contacts.filter((c) => c.contact_type === "email" && c.purpose !== "hiring");
          return (
            <li key={index} className="rounded border border-slate-200 bg-white p-2 text-sm"
                data-testid="chat-company-card">
              <p className="font-medium text-slate-900">{get(card, "name")}</p>
              <p className="text-xs text-slate-600">
                {[get(card, "area"), get(card, "city"), get(card, "industry"),
                  get<boolean>(card, "size_verified") ? get(card, "size_range") : "size not confirmed"]
                  .filter(Boolean).join(" \u00b7 ")}
              </p>
              {(hr.length > 0 || general.length > 0) && (
                <ul className="mt-1 text-xs text-slate-700">
                  {hr.map((c) => (
                    <li key={c.value}>
                      Hiring:{" "}
                      <a className="text-blue-700 hover:underline" href={`mailto:${c.value}`}>{c.value}</a>
                      {c.source_url && (
                        <>
                          {" "}
                          <a className="text-slate-500 hover:underline" href={c.source_url}
                             target="_blank" rel="noreferrer noopener">(source)</a>
                        </>
                      )}
                    </li>
                  ))}
                  {general.map((c) => <li key={c.value}>General: {c.value}</li>)}
                </ul>
              )}
              {get(card, "careers_url") && (
                <a className="text-xs text-blue-700 hover:underline"
                   href={String(get(card, "careers_url"))} target="_blank" rel="noreferrer noopener">
                  Careers page
                </a>
              )}
            </li>
          );
        }
        if (type === "links") {
          const role = String(get(card, "role") ?? "");
          const city = String(get(card, "city") ?? "") as JobCity | "";
          const experience = String(get(card, "experience") ?? "") as "fresher" | "internship" | "";
          const company = String(get(card, "company") ?? "");
          return (
            <li key={index} className="rounded border border-slate-200 bg-white p-2 text-sm"
                data-testid="chat-links-card">
              <p className="text-xs text-slate-600">LinkedIn searches open in your own browser.</p>
              <div className="mt-1 flex flex-wrap gap-3 text-xs">
                <a className="text-blue-700 hover:underline" target="_blank" rel="noreferrer noopener"
                   href={linkedInJobSearchUrl({ role, city, experience })}>
                  Search LinkedIn jobs
                </a>
                {company && (
                  <a className="text-blue-700 hover:underline" target="_blank" rel="noreferrer noopener"
                     href={linkedInRecruiterSearchUrl(company)}>
                    Recruiters at {company}
                  </a>
                )}
              </div>
            </li>
          );
        }
        if (type === "application") {
          return (
            <li key={index} className="rounded border border-slate-200 bg-white p-2 text-sm"
                data-testid="chat-application-card">
              <p className="font-medium text-slate-900">{get(card, "job_title") ?? "Untitled role"}</p>
              <p className="text-xs text-slate-600">
                {get(card, "company_name") ?? "No company"} &middot;{" "}
                {STATUS_LABEL[String(get(card, "status"))] ?? String(get(card, "status"))}
                {get(card, "follow_up_on") && ` \u00b7 follow up ${get(card, "follow_up_on")}`}
              </p>
            </li>
          );
        }
        if (type === "preferences") {
          const list = (key: string) => (get<string[]>(card, key) ?? []).join(", ") || "none";
          return (
            <li key={index} className="rounded border border-slate-200 bg-white p-2 text-xs text-slate-700"
                data-testid="chat-preferences-card">
              <p>Roles: {list("roles")}</p>
              <p>Locations: {list("locations")}</p>
              <p>Work modes: {list("work_modes")}</p>
              <p>Job types: {list("job_types")}</p>
              <p>Experience: {String(get(card, "experience_level") ?? "not set")}</p>
            </li>
          );
        }
        if (type === "document") {
          return (
            <li key={index} className="rounded border border-slate-200 bg-white p-2 text-sm"
                data-testid="chat-document-card">
              <p className="font-medium text-slate-900">{get(card, "title") ?? "Document"}</p>
              <p className="text-xs text-slate-600">
                Draft &middot; needs your approval before you can download it.
              </p>
              <a className="text-xs text-blue-700 hover:underline" href="/documents">Open Documents</a>
            </li>
          );
        }
        if (type === "discovery_run") {
          return (
            <li key={index} className="rounded border border-slate-200 bg-white p-2 text-xs text-slate-700"
                data-testid="chat-discovery-card">
              A company search was queued. It runs in the background; new companies appear on the
              Companies page.
            </li>
          );
        }
        return null;
      })}
    </ul>
  );
}
