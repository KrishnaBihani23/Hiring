import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "../lib/api";
import { APPLICATION_STATUSES, type Application, type ApplicationSummary } from "../lib/types";
import { EmptyState } from "../components/EmptyState";
import { ApplicationCard } from "../components/applications/ApplicationCard";
import { AddApplicationForm } from "../components/applications/AddApplicationForm";

const STATUS_LABEL: Record<string, string> = {
  saved: "Saved",
  preparing: "Preparing",
  ready_to_apply: "Ready to apply",
  applied: "Applied",
  assessment: "Assessment",
  interview: "Interview",
  offer: "Offer",
  selected: "Selected",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
};

export function Applications() {
  const [applications, setApplications] = useState<Application[] | null>(null);
  const [summary, setSummary] = useState<ApplicationSummary | null>(null);
  const [view, setView] = useState<"list" | "board">("list");
  const [q, setQ] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const [adding, setAdding] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const search = new URLSearchParams({ limit: "200" });
    if (q.trim()) search.set("q", q.trim());
    if (statusFilter) search.set("status", statusFilter);
    if (showArchived) search.set("include_archived", "true");
    try {
      const [rows, totals] = await Promise.all([
        apiFetch<Application[]>(`/applications?${search.toString()}`),
        apiFetch<ApplicationSummary>("/applications/summary"),
      ]);
      setApplications(rows);
      setSummary(totals);
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }, [q, statusFilter, showArchived]);

  useEffect(() => {
    void load();
  }, [load]);

  const byStatus = useMemo(() => {
    const groups: Record<string, Application[]> = {};
    for (const status of APPLICATION_STATUSES) groups[status] = [];
    for (const application of applications ?? []) {
      (groups[application.status] ??= []).push(application);
    }
    return groups;
  }, [applications]);

  async function change(application: Application, patch: Record<string, unknown>) {
    await apiFetch(`/applications/${application.id}`, {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
    await load();
  }

  async function remove(application: Application) {
    if (!window.confirm("Delete this application and its history?")) return;
    await apiFetch(`/applications/${application.id}`, { method: "DELETE" });
    await load();
  }

  const select = "mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-sm";

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Applications</h1>
          <p className="text-sm text-slate-600">
            Every application you are tracking, with its history. Dates are shown in Indian time.
          </p>
        </div>
        <button
          type="button"
          className="rounded bg-blue-700 px-3 py-2 text-sm font-medium text-white hover:bg-blue-800"
          onClick={() => setAdding((v) => !v)}
        >
          {adding ? "Cancel" : "Add an application"}
        </button>
      </div>

      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}

      {adding && (
        <AddApplicationForm
          onAdded={async () => {
            setAdding(false);
            await load();
          }}
        />
      )}

      {summary && (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            ["Active", summary.active],
            ["Applied", summary.by_status.applied ?? 0],
            ["Interviews", summary.by_status.interview ?? 0],
            ["Offers", summary.by_status.offer ?? 0],
          ].map(([label, value]) => (
            <div key={String(label)} className="rounded border border-slate-200 bg-white p-3">
              <p className="text-xs text-slate-500">{label}</p>
              <p className="text-2xl font-semibold text-slate-900">{value}</p>
            </div>
          ))}
        </div>
      )}

      <form className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" onSubmit={(e) => e.preventDefault()}
            aria-label="Filter applications">
        <label className="text-xs font-medium text-slate-600">
          Search
          <input className={select} value={q} onChange={(e) => setQ(e.target.value)}
                 placeholder="Role, company or note" />
        </label>
        <label className="text-xs font-medium text-slate-600">
          Status
          {/* An explicit aria-label, because the implicit name from the wrapping
              label would otherwise include every option's text - and "Interview"
              contains "view", which collides with the View select below. */}
          <select className={select} aria-label="Status" value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}>
            <option value="">All</option>
            {APPLICATION_STATUSES.map((status) => (
              <option key={status} value={status}>{STATUS_LABEL[status]}</option>
            ))}
          </select>
        </label>
        <label className="text-xs font-medium text-slate-600">
          View
          <select className={select} aria-label="View" value={view}
                  onChange={(e) => setView(e.target.value as "list" | "board")}>
            <option value="list">List</option>
            <option value="board">Board</option>
          </select>
        </label>
        <label className="flex items-end gap-2 pb-1 text-sm text-slate-700">
          <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
          Include archived
        </label>
      </form>

      {applications === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : applications.length === 0 ? (
        <EmptyState
          title="Nothing tracked yet"
          description="Add an application from a job, from a company, or by hand. Opening an apply link never marks a job as applied on its own."
        />
      ) : view === "list" ? (
        <ul className="space-y-3" data-testid="application-list">
          {applications.map((application) => (
            <ApplicationCard key={application.id} application={application}
                             onChange={change} onDelete={remove} />
          ))}
        </ul>
      ) : (
        <div className="overflow-x-auto pb-2" data-testid="application-board">
          <div className="flex min-w-max gap-3">
            {APPLICATION_STATUSES.map((status) => (
              <div key={status} className="w-64 shrink-0 rounded border border-slate-200 bg-slate-50 p-2">
                <p className="mb-2 text-xs font-semibold text-slate-700">
                  {STATUS_LABEL[status]} ({byStatus[status]?.length ?? 0})
                </p>
                <ul className="space-y-2">
                  {(byStatus[status] ?? []).map((application) => (
                    <ApplicationCard key={application.id} application={application} compact
                                     onChange={change} onDelete={remove} />
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
