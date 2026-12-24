import { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
import type { GeneratedDocument } from "../lib/types";
import { EmptyState } from "../components/EmptyState";

export function Documents() {
  const [documents, setDocuments] = useState<GeneratedDocument[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<GeneratedDocument[]>("/documents")
      .then(setDocuments)
      .catch((err: Error) => setError(err.message));
  }, []);

  if (error) {
    return <p className="text-sm text-red-600">Could not load documents: {error}</p>;
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Documents</h1>

      {documents === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : documents.length === 0 ? (
        <EmptyState
          title="No documents yet"
          description="Tailored resumes and cover letters you generate will show up here. This isn't built yet."
        />
      ) : (
        <ul className="space-y-2">
          {documents.map((doc) => (
            <li key={doc.id} className="rounded-lg border border-slate-200 bg-white px-4 py-3">
              <p className="font-medium text-slate-900">{doc.title ?? doc.document_type}</p>
              <p className="text-sm text-slate-500">{doc.document_type}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
