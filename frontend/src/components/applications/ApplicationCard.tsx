import { useEffect, useState } from "react";
import { apiFetch } from "../../lib/api";
import { APPLICATION_STATUSES, type Application, type ApplicationEvent } from "../../lib/types";

const STATUS_LABEL: Record<string, string> = {
  saved: "Saved", preparing: "Preparing", ready_to_apply: "Ready to apply", applied: "Applied",
  assessment: "Assessment", interview: "Interview", offer: "Offer", selected: "Selected",
  rejected: "Rejected", withdrawn: "Withdrawn",
};

const STATUS_STYLE: Record<string, string> = {
  saved: "bg-slate-100 text-slate-700",
  preparing: "bg-sky-100 text-sky-800",
  ready_to_apply: "bg-indigo-100 text-indigo-800",
  applied: "bg-blue-100 text-blue-800",
  assessment: "bg-amber-100 text-amber-800",
  interview: "bg-violet-100 text-violet-800",
  offer: "bg-emerald-100 text-emerald-800",
  selected: "bg-emerald-200 text-emerald-900",
  rejected: "bg-rose-100 text-rose-800",
  withdrawn: "bg-slate-200 text-slate-600",
};

const EVENT_LABEL: Record<string, string> = {
  created: "Added", status_changed: "Status changed", note_added: "Note added",
  document_linked: "Document linked", reminder_set: "Date set",
};

/** Shows a date the way the user in India sees it. */
function istDate(value: string | null): string {
  if (!value) return "";
  const date = new Date(value.length <= 10 ? `${value}T00:00:00+05:30` : value);
  return date.toLocaleString("en-IN", {
    timeZone: "Asia/Kolkata",
    dateStyle: "medium",
    ...(value.length > 10 ? { timeStyle: "short" as const } : {}),
  });
}

interface Props {
  application: Application;
  compact?: boolean;
  onChange: (application: Application, patch: Record<string, unknown>) => Promise<void>;
  onDelete: (application: Application) => Promise<void>;
}

export function ApplicationCard({ application, compact, onChange, onDelete }: Props) {
  const [open, setOpen] = useState(false);
  const [notes, setNotes] = useState(application.notes ?? "");
  const [busy, setBusy] = useState(false);
  // The list endpoint does not attach history (it would mean one extra query
  // per row); the full record, events included, is fetched the first time
  // this card's details are opened.
  const [events, setEvents] = useState<ApplicationEvent[]>(application.events);
  const [loadingHistory, setLoadingHistory] = useState(false);

  useEffect(() => {
    if (!open || events.length > 0 || loadingHistory) return;
    setLoadingHistory(true);
    apiFetch<ApplicationEvent[]>(`/applications/${application.id}/events`)
      .then(setEvents)
      .catch(() => undefined)
      .finally(() => setLoadingHistory(false));
    // Only when first opened for this application; re-fetching on every
    // keystroke elsewhere in the card would be wasteful.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, application.id]);

  async function run(patch: Record<string, unknown>) {
    setBusy(true);
    try {
      await onChange(application, patch);
      // A change just added a new history entry; if the panel is open, the
      // list is refetched too (by the caller), but that never carries
      // events, so the local copy needs its own refresh to show it.
      if (open) {
        apiFetch<ApplicationEvent[]>(`/applications/${application.id}/events`)
          .then(setEvents)
          .catch(() => undefined);
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="rounded-lg border border-slate-200 bg-white p-3" data-testid="application-card">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate font-medium text-slate-900">{application.job_title ?? "Untitled role"}</p>
          <p className="truncate text-xs text-slate-500">
            {application.company_name ?? "No company"}
            {application.job_snapshot?.entered_by_user ? " · added by you" : ""}
          </p>
        </div>
        <span className={`shrink-0 rounded px-2 py-0.5 text-xs ${STATUS_STYLE[application.status]}`}>
          {STATUS_LABEL[application.status]}
        </span>
      </div>

      {!compact && (
        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-600">
          {application.applied_on && <span>Applied {istDate(application.applied_on)}</span>}
          {application.deadline_on && <span>Deadline {istDate(application.deadline_on)}</span>}
          {application.interview_at && (
            <span className="text-violet-700">Interview {istDate(application.interview_at)}</span>
          )}
          {application.follow_up_on && (
            <span className="text-amber-700">Follow up {istDate(application.follow_up_on)}</span>
          )}
        </div>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-2 text-sm">
        <label className="text-xs text-slate-500">
          <span className="sr-only">Status for {application.job_title}</span>
          <select
            className="rounded border border-slate-300 px-1.5 py-1 text-xs"
            value={application.status}
            disabled={busy}
            aria-label={`Status for ${application.job_title ?? "application"}`}
            onChange={(e) => void run({ status: e.target.value })}
          >
            {APPLICATION_STATUSES.map((status) => (
              <option key={status} value={status}>{STATUS_LABEL[status]}</option>
            ))}
          </select>
        </label>
        <button type="button" className="text-xs text-blue-700 hover:underline"
                onClick={() => setOpen((v) => !v)} aria-expanded={open}>
          {open ? "Hide details" : "Details"}
        </button>
        {application.job_url && (
          <a className="text-xs text-blue-700 hover:underline" href={application.job_url}
             target="_blank" rel="noreferrer noopener">
            Open posting
          </a>
        )}
        <button type="button" className="text-xs text-red-700 hover:underline"
                onClick={() => void onDelete(application)}>
          Delete
        </button>
      </div>

      {open && (
        <div className="mt-3 space-y-3 border-t border-slate-100 pt-3 text-sm">
          <div className="grid gap-2 sm:grid-cols-2">
            <label className="text-xs font-medium text-slate-600">
              Applied on
              <input type="date" className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
                     value={application.applied_on ?? ""}
                     onChange={(e) => void run({ applied_on: e.target.value || null })} />
            </label>
            <label className="text-xs font-medium text-slate-600">
              Deadline
              <input type="date" className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
                     value={application.deadline_on ?? ""}
                     onChange={(e) => void run({ deadline_on: e.target.value || null })} />
            </label>
            <label className="text-xs font-medium text-slate-600">
              Interview (Indian time)
              <input type="datetime-local" className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
                     value={application.interview_at ? application.interview_at.slice(0, 16) : ""}
                     onChange={(e) => void run({ interview_at: e.target.value ? `${e.target.value}:00+05:30` : null })} />
            </label>
            <label className="text-xs font-medium text-slate-600">
              Next follow-up
              <input type="date" className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
                     value={application.follow_up_on ?? ""}
                     onChange={(e) => void run({ follow_up_on: e.target.value || null })} />
            </label>
          </div>

          <label className="block text-xs font-medium text-slate-600">
            Notes
            <textarea className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm" rows={3}
                      value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <button type="button" disabled={busy}
                  className="rounded border border-slate-300 px-2 py-1 text-xs hover:bg-slate-50"
                  onClick={() => void run({ notes })}>
            Save notes
          </button>

          {(application.resume_document_id || application.cover_letter_document_id) && (
            <p className="text-xs text-slate-600">
              Using the resume and cover letter version you approved for this job.
            </p>
          )}

          <div>
            <p className="text-xs font-semibold text-slate-700">History</p>
            <ul className="mt-1 space-y-0.5 text-xs text-slate-600" data-testid="application-history">
              {loadingHistory && <li>Loading...</li>}
              {!loadingHistory && events.length === 0 && <li>No history yet.</li>}
              {events.map((event) => (
                <li key={event.id}>
                  {istDate(event.happened_at)} — {EVENT_LABEL[event.event_type] ?? event.event_type}
                  {event.from_status && event.to_status &&
                    `: ${STATUS_LABEL[event.from_status]} to ${STATUS_LABEL[event.to_status]}`}
                  {!event.from_status && event.to_status && `: ${STATUS_LABEL[event.to_status]}`}
                </li>
              ))}
            </ul>
            <p className="mt-1 text-xs text-slate-400">
              This history is kept as it happened and cannot be edited.
            </p>
          </div>
        </div>
      )}
    </li>
  );
}
