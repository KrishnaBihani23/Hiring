import { useState, type FormEvent } from "react";
import { apiFetch } from "../../lib/api";
import type { Job } from "../../lib/types";

const input = "mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm";

export function PasteJobForm({ onSaved, onCancel }: { onSaved: (job: Job) => void; onCancel: () => void }) {
  const [title, setTitle] = useState("");
  const [company, setCompany] = useState("");
  const [location, setLocation] = useState("");
  const [link, setLink] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (description.trim().length < 20) {
      setError("Paste the job description (at least 20 characters).");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const job = await apiFetch<Job>("/jobs", {
        method: "POST",
        body: JSON.stringify({
          title, description,
          company_name: company || null,
          location: location || null,
          job_url: link || null,
        }),
      });
      onSaved(job);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={(e) => void submit(e)} aria-label="Paste a job" className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
      <p className="text-sm text-slate-600">
        Only you can see jobs you paste. We store the link as you give it and never open it.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-xs font-medium text-slate-600">Job title *
          <input required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} className={input} />
        </label>
        <label className="text-xs font-medium text-slate-600">Company
          <input maxLength={200} value={company} onChange={(e) => setCompany(e.target.value)} className={input} />
        </label>
        <label className="text-xs font-medium text-slate-600">Location
          <input maxLength={200} value={location} onChange={(e) => setLocation(e.target.value)} placeholder="e.g. Pune" className={input} />
        </label>
        <label className="text-xs font-medium text-slate-600">Link to the posting
          <input type="url" maxLength={2000} value={link} onChange={(e) => setLink(e.target.value)} placeholder="https://..." className={input} />
        </label>
      </div>
      <label className="block text-xs font-medium text-slate-600">Job description *
        <textarea required rows={6} maxLength={20000} value={description} onChange={(e) => setDescription(e.target.value)} className={input} />
      </label>
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      <div className="flex gap-2">
        <button type="submit" disabled={saving} className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
          {saving ? "Saving..." : "Save job"}
        </button>
        <button type="button" onClick={onCancel} className="rounded-md border border-slate-300 px-4 py-2 text-sm">Cancel</button>
      </div>
    </form>
  );
}
