import { useState } from "react";
import { apiFetch } from "../../lib/api";
import { APPLICATION_STATUSES, type Application } from "../../lib/types";

const STATUS_LABEL: Record<string, string> = {
  saved: "Saved", preparing: "Preparing", ready_to_apply: "Ready to apply", applied: "Applied",
  assessment: "Assessment", interview: "Interview", offer: "Offer", selected: "Selected",
  rejected: "Rejected", withdrawn: "Withdrawn",
};

/** Adds an application by hand. Adding from a job or a company happens on
 *  those pages, which pass the job or company id. */
export function AddApplicationForm({ onAdded }: { onAdded: () => Promise<void> }) {
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [url, setUrl] = useState("");
  const [status, setStatus] = useState("saved");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await apiFetch<Application>("/applications", {
        method: "POST",
        body: JSON.stringify({
          job_title: title.trim(),
          company_name: company.trim() || null,
          job_url: url.trim() || null,
          status,
        }),
      });
      setTitle("");
      setCompany("");
      setUrl("");
      await onAdded();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const field = "mt-1 w-full rounded border border-slate-300 px-2 py-1.5 text-sm";

  return (
    <form className="space-y-3 rounded border border-slate-200 bg-slate-50 p-3" onSubmit={submit}
          aria-label="Add an application">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <label className="text-xs font-medium text-slate-600">
          Role *
          <input className={field} value={title} required maxLength={300}
                 onChange={(e) => setTitle(e.target.value)} placeholder="Backend Developer" />
        </label>
        <label className="text-xs font-medium text-slate-600">
          Company
          <input className={field} value={company} maxLength={200}
                 onChange={(e) => setCompany(e.target.value)} placeholder="Acme Software" />
        </label>
        <label className="text-xs font-medium text-slate-600">
          Link
          <input className={field} value={url} maxLength={2000} onChange={(e) => setUrl(e.target.value)}
                 placeholder="https://..." />
        </label>
        <label className="text-xs font-medium text-slate-600">
          Status
          <select className={field} value={status} onChange={(e) => setStatus(e.target.value)}>
            {APPLICATION_STATUSES.map((value) => (
              <option key={value} value={value}>{STATUS_LABEL[value]}</option>
            ))}
          </select>
        </label>
      </div>
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      <button type="submit" disabled={busy}
              className="rounded bg-blue-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-60">
        {busy ? "Adding..." : "Add"}
      </button>
    </form>
  );
}
