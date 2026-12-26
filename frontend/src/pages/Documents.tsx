import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiFetch, apiFetchBlob } from "../lib/api";
import type { DocumentBlock, GeneratedDocument, Job } from "../lib/types";
import { EmptyState } from "../components/EmptyState";
import { DocumentEditor } from "../components/documents/DocumentEditor";

const KIND_LABEL: Record<string, string> = {
  resume: "Tailored resume",
  cover_letter: "Cover letter",
  answers: "Application answers",
};

export function Documents() {
  const [params, setParams] = useSearchParams();
  const jobId = params.get("job") ?? "";
  const [documents, setDocuments] = useState<GeneratedDocument[] | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [open, setOpen] = useState<GeneratedDocument | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setDocuments(await apiFetch<GeneratedDocument[]>("/documents"));
      setError(null);
    } catch (err) {
      setError((err as Error).message);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!jobId) {
      setJob(null);
      return;
    }
    apiFetch<Job>(`/jobs/${jobId}`).then(setJob).catch(() => setJob(null));
  }, [jobId]);

  async function create(kind: string) {
    if (!jobId) return;
    setBusy(true);
    setError(null);
    try {
      const made = await apiFetch<GeneratedDocument>("/documents", {
        method: "POST",
        body: JSON.stringify({ job_id: jobId, document_type: kind }),
      });
      await load();
      setOpen(made);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function save(document: GeneratedDocument, blocks: DocumentBlock[], questions: GeneratedDocument["questions"], inputs: GeneratedDocument["needs_user_input"]) {
    const updated = await apiFetch<GeneratedDocument>(`/documents/${document.id}`, {
      method: "PATCH",
      body: JSON.stringify({ blocks, questions, needs_user_input: inputs }),
    });
    setOpen(updated);
    await load();
  }

  async function approve(document: GeneratedDocument) {
    const updated = await apiFetch<GeneratedDocument>(`/documents/${document.id}/approve`, {
      method: "POST",
    });
    setOpen(updated);
    await load();
  }

  async function download(document: GeneratedDocument, format: "docx" | "pdf") {
    const blob = await apiFetchBlob(`/documents/${document.id}/download/${format}`);
    const url = URL.createObjectURL(blob);
    const link = window.document.createElement("a");
    link.href = url;
    link.download = `${document.title ?? "document"}.${format}`;
    link.click();
    URL.revokeObjectURL(url);
  }

  async function remove(document: GeneratedDocument) {
    if (!window.confirm("Delete this version? Your original resume and profile are not touched.")) return;
    await apiFetch(`/documents/${document.id}`, { method: "DELETE" });
    if (open?.id === document.id) setOpen(null);
    await load();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-900">Documents</h1>
        <p className="max-w-2xl text-sm text-slate-600">
          A tailored resume, cover letter and answers, built only from profile details you have
          confirmed. Every line shows where it came from. Nothing can be downloaded until you have
          approved it, and your original resume is never changed.
        </p>
      </div>

      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}

      {jobId && (
        <div className="space-y-2 rounded border border-slate-200 bg-slate-50 p-3">
          <p className="text-sm text-slate-700">
            For <strong>{job?.title ?? "this job"}</strong>
            {job?.company_name ? ` at ${job.company_name}` : ""}
          </p>
          <div className="flex flex-wrap gap-2">
            {(["resume", "cover_letter", "answers"] as const).map((kind) => (
              <button
                key={kind}
                type="button"
                disabled={busy}
                onClick={() => create(kind)}
                className="rounded bg-blue-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-60"
              >
                {busy ? "Working..." : `Make a ${KIND_LABEL[kind].toLowerCase()}`}
              </button>
            ))}
            <button type="button" className="text-sm text-slate-600 hover:underline" onClick={() => setParams({})}>
              Clear
            </button>
          </div>
        </div>
      )}

      {open && (
        <DocumentEditor
          document={open}
          onSave={save}
          onApprove={approve}
          onDownload={download}
          onClose={() => setOpen(null)}
        />
      )}

      {documents === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : documents.length === 0 ? (
        <EmptyState
          title="No documents yet"
          description="Open a job from the Jobs or Matches page and choose 'Tailor documents' to build one from your profile."
        />
      ) : (
        <ul className="space-y-2">
          {documents.map((document) => (
            <li
              key={document.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-white p-3"
              data-testid="document-row"
            >
              <div className="min-w-0">
                <p className="truncate font-medium text-slate-900">
                  {KIND_LABEL[document.document_type] ?? document.document_type}
                  {document.job_title ? ` - ${document.job_title}` : ""}
                </p>
                <p className="text-xs text-slate-500">
                  {document.company_name ?? "No company"} ·{" "}
                  {document.status === "approved" ? "Approved" : "Draft"} ·{" "}
                  {document.created_at?.slice(0, 10)}
                  {document.rejected_lines.length > 0 &&
                    ` · ${document.rejected_lines.length} AI line(s) rejected`}
                </p>
              </div>
              <div className="flex flex-wrap gap-2 text-sm">
                <button type="button" className="text-blue-700 hover:underline" onClick={() => setOpen(document)}>
                  Open
                </button>
                {document.status === "approved" && (
                  <>
                    <button type="button" className="text-blue-700 hover:underline" onClick={() => download(document, "pdf")}>
                      PDF
                    </button>
                    <button type="button" className="text-blue-700 hover:underline" onClick={() => download(document, "docx")}>
                      DOCX
                    </button>
                  </>
                )}
                <button type="button" className="text-red-700 hover:underline" onClick={() => remove(document)}>
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
