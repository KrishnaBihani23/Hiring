import { useRef, useState } from "react";
import { ApiError, apiFetch } from "../../lib/api";
import type { Resume, ResumeStatus } from "../../lib/types";
import { EmptyState } from "../EmptyState";

const STATUS_LABEL: Record<ResumeStatus, string> = {
  uploaded: "Waiting to be read",
  processing: "Reading your resume...",
  needs_review: "Ready for your review",
  completed: "Done",
  failed: "Could not be processed",
};

const STATUS_STYLE: Record<ResumeStatus, string> = {
  uploaded: "bg-slate-100 text-slate-700",
  processing: "bg-blue-50 text-blue-700",
  needs_review: "bg-amber-50 text-amber-800",
  completed: "bg-emerald-50 text-emerald-700",
  failed: "bg-red-50 text-red-700",
};

const MAX_BYTES = 5 * 1024 * 1024;

interface ResumeSectionProps {
  resumes: Resume[];
  onChanged: () => void;
  onUseContact: (kind: "email" | "phone" | "link", value: string) => void;
}

export function ResumeSection({ resumes, onChanged, onUseContact }: ResumeSectionProps) {
  const [consent, setConsent] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  function pick(selected: File | null) {
    setError(null);
    if (selected && selected.size > MAX_BYTES) {
      setError("The file is larger than 5 MB.");
      setFile(null);
      return;
    }
    if (selected && !/\.(pdf|docx)$/i.test(selected.name)) {
      setError("Only PDF and Word (.docx) files are accepted.");
      setFile(null);
      return;
    }
    setFile(selected);
  }

  async function upload() {
    if (!file || !consent) return;
    const form = new FormData();
    form.append("file", file);
    form.append("ai_consent", "true");
    setUploading(true);
    setError(null);
    try {
      await apiFetch<Resume>("/resumes", { method: "POST", body: form });
      setFile(null);
      if (inputRef.current) inputRef.current.value = "";
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setUploading(false);
    }
  }

  async function retry(resume: Resume) {
    try {
      await apiFetch(`/resumes/${resume.id}/retry`, { method: "POST" });
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function remove(resume: Resume) {
    if (!window.confirm(`Delete "${resume.file_name}"? The file and everything read from it will be removed.`)) return;
    try {
      await apiFetch(`/resumes/${resume.id}`, { method: "DELETE" });
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        const count = (err.detail as { count?: number } | null)?.count ?? 0;
        const sure = window.confirm(
          `You already confirmed ${count} item(s) from this resume. Deleting the resume deletes them too. Continue?`,
        );
        if (!sure) return;
        try {
          await apiFetch(`/resumes/${resume.id}?delete_confirmed_items=true`, { method: "DELETE" });
        } catch (inner) {
          setError((inner as Error).message);
          return;
        }
      } else {
        setError((err as Error).message);
        return;
      }
    }
    onChanged();
  }

  return (
    <section className="space-y-3" aria-labelledby="resumes-heading">
      <h2 id="resumes-heading" className="text-lg font-semibold text-slate-900">Resumes</h2>

      <div className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
        <p className="text-sm text-slate-700">
          Upload a PDF or Word (.docx) resume, up to 5 MB. We store the original file privately and never change it.
        </p>
        <div className="rounded-md bg-slate-50 p-3 text-xs text-slate-600">
          <p className="font-medium text-slate-700">How your resume is processed</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            <li>Your email address and phone number are found by our own code and removed before anything is sent to AI.</li>
            <li>The rest of the text is sent to an AI service to list your education, experience, projects, skills, certifications and achievements.</li>
            <li>Nothing is added to your profile until you review and confirm it. You can delete the resume and everything read from it at any time.</li>
          </ul>
        </div>
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={consent}
            onChange={(e) => setConsent(e.target.checked)}
            className="mt-0.5"
          />
          <span>I agree that my resume text (without email and phone) is processed by an AI service as described above.</span>
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <input
            ref={inputRef}
            type="file"
            aria-label="Resume file"
            accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            onChange={(e) => pick(e.target.files?.[0] ?? null)}
            className="max-w-full text-sm"
          />
          <button
            onClick={() => void upload()}
            disabled={!file || !consent || uploading}
            className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
          >
            {uploading ? "Uploading..." : "Upload"}
          </button>
        </div>
        {!consent && file && <p className="text-xs text-slate-500">Tick the box above to upload.</p>}
        {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      </div>

      {resumes.length === 0 ? (
        <EmptyState
          title="No resumes yet"
          description="Upload your resume to fill your profile faster, or add your details manually below."
        />
      ) : (
        <ul className="space-y-2">
          {resumes.map((resume) => {
            const contact = resume.extracted_contact ?? {};
            const busy = resume.status === "uploaded" || resume.status === "processing";
            return (
              <li key={resume.id} className="rounded-lg border border-slate-200 bg-white p-4 text-sm" data-testid="resume-row">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="min-w-0 break-all font-medium text-slate-800">{resume.file_name}</span>
                  <span className={`rounded-full px-2 py-0.5 text-xs ${STATUS_STYLE[resume.status]}`}>
                    {busy && <span className="mr-1 inline-block h-2 w-2 animate-pulse rounded-full bg-current" />}
                    {STATUS_LABEL[resume.status]}
                  </span>
                </div>
                {resume.message && <p className="mt-2 text-sm text-slate-600">{resume.message}</p>}
                {(resume.stats?.items_dropped ?? 0) > 0 && (
                  <p className="mt-1 text-xs text-slate-500">
                    {resume.stats.items_dropped} suggestion(s) were discarded because we couldn't find them in your resume.
                  </p>
                )}
                {(resume.stats?.instructions_removed ?? 0) > 0 && (
                  <p className="mt-1 text-xs text-amber-700">
                    Some text in this file looked like instructions to an AI and was ignored.
                  </p>
                )}
                {(contact.emails?.length || contact.phones?.length || contact.links?.length) ? (
                  <div className="mt-2 text-xs text-slate-600">
                    <p className="font-medium text-slate-700">Contact details found</p>
                    <div className="mt-1 flex flex-wrap gap-1.5">
                      {contact.emails?.map((v) => (
                        <button key={v} onClick={() => onUseContact("email", v)} className="rounded border border-slate-200 px-2 py-0.5 hover:bg-slate-50">
                          Use email {v}
                        </button>
                      ))}
                      {contact.phones?.map((v) => (
                        <button key={v} onClick={() => onUseContact("phone", v)} className="rounded border border-slate-200 px-2 py-0.5 hover:bg-slate-50">
                          Use phone {v}
                        </button>
                      ))}
                      {contact.links?.map((v) => (
                        <button key={v} onClick={() => onUseContact("link", v)} className="rounded border border-slate-200 px-2 py-0.5 hover:bg-slate-50">
                          Add link {v}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
                <div className="mt-3 flex flex-wrap gap-2">
                  {resume.can_retry && (
                    <button onClick={() => void retry(resume)} className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium">
                      {resume.notice === "ai_not_configured" ? "Process with AI" : "Try again"}
                    </button>
                  )}
                  <button onClick={() => void remove(resume)} className="rounded-md border border-red-200 px-2.5 py-1 text-xs font-medium text-red-700">
                    Delete resume
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
