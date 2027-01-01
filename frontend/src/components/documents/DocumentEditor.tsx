import { useEffect, useState } from "react";
import type { DocumentBlock, GeneratedDocument } from "../../lib/types";

const ORIGIN_LABEL: Record<string, string> = {
  code: "From your profile",
  reworded: "Reworded by AI, checked against your profile",
  original: "Your profile's own words (the AI version was rejected)",
  user: "Written by you",
};

const ORIGIN_STYLE: Record<string, string> = {
  code: "bg-slate-100 text-slate-700",
  reworded: "bg-sky-100 text-sky-800",
  original: "bg-amber-100 text-amber-800",
  user: "bg-emerald-100 text-emerald-800",
};

interface Props {
  document: GeneratedDocument;
  onSave: (
    document: GeneratedDocument,
    blocks: DocumentBlock[],
    questions: GeneratedDocument["questions"],
    inputs: GeneratedDocument["needs_user_input"],
  ) => Promise<void>;
  onApprove: (document: GeneratedDocument) => Promise<void>;
  onDownload: (document: GeneratedDocument, format: "docx" | "pdf") => Promise<void>;
  onClose: () => void;
}

export function DocumentEditor({ document, onSave, onApprove, onDownload, onClose }: Props) {
  const [blocks, setBlocks] = useState<DocumentBlock[]>(document.blocks);
  const [questions, setQuestions] = useState(document.questions);
  const [inputs, setInputs] = useState(document.needs_user_input);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // After a save or an approval the server sends the document back - with the
  // lines it marked as the user's own - so the editor follows it.
  useEffect(() => {
    setBlocks(document.blocks);
    setQuestions(document.questions);
    setInputs(document.needs_user_input);
  }, [document.id, document.updated_at, document.status, document.blocks, document.questions, document.needs_user_input]);

  const approved = document.status === "approved";

  function edit(index: number, text: string) {
    setBlocks((list) => list.map((b, i) => (i === index ? { ...b, text } : b)));
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-4 rounded-lg border border-slate-300 bg-white p-4" data-testid="document-editor">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">{document.title}</h2>
          <p className="text-xs text-slate-500">
            {approved ? "Approved" : "Draft"}
            {document.llm_model && ` · built with ${document.llm_model}`}
            {document.input_tokens > 0 &&
              ` · ${document.input_tokens + document.output_tokens} AI tokens`}
          </p>
        </div>
        <button type="button" className="text-sm text-slate-600 hover:underline" onClick={onClose}>
          Close
        </button>
      </div>

      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}

      {document.advice.length > 0 && (
        <div className="rounded border border-blue-200 bg-blue-50 p-3 text-sm" data-testid="document-advice">
          <p className="font-medium text-blue-900">To make this stronger</p>
          <ul className="mt-1 list-inside list-disc text-blue-800">
            {document.advice.map((note, index) => (
              <li key={index}>{note}</li>
            ))}
          </ul>
        </div>
      )}

      {document.missing_skills.length > 0 && (
        <div className="rounded border border-amber-200 bg-amber-50 p-3 text-sm" data-testid="missing-skills">
          <p className="font-medium text-amber-900">This job also asks for skills you have not listed</p>
          <ul className="mt-1 list-inside list-disc text-amber-800">
            {document.missing_skills.map((skill) => (
              <li key={skill.name}>
                {skill.name}
                {skill.source_text && <span className="text-amber-700"> &mdash; &ldquo;{skill.source_text}&rdquo;</span>}
              </li>
            ))}
          </ul>
          <p className="mt-1 text-xs text-amber-700">
            These are not written into your document. Add them to your profile only if you really have them.
          </p>
        </div>
      )}

      {document.rejected_lines.length > 0 && (
        <div className="rounded border border-red-200 bg-red-50 p-3 text-sm" data-testid="rejected-lines">
          <p className="font-medium text-red-900">
            {document.rejected_lines.length} AI line(s) were rejected and not used
          </p>
          <ul className="mt-1 space-y-1 text-red-800">
            {document.rejected_lines.map((line, index) => (
              <li key={`${line.item_id}-${index}`}>
                &ldquo;{line.text}&rdquo; &mdash; {line.reasons.join("; ")}
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-2">
        <h3 className="text-sm font-semibold text-slate-700">The document, line by line</h3>
        <p className="text-xs text-slate-500">
          The left side is where each line came from. You can change any line you wrote or the AI
          reworded; facts copied from your profile are locked.
        </p>
        <ul className="space-y-2">
          {blocks.map((block, index) => (
            <li key={`${block.item_id}-${index}`} className="grid gap-1 sm:grid-cols-[14rem_1fr] sm:items-start">
              <span className={`inline-block rounded px-2 py-0.5 text-xs ${ORIGIN_STYLE[block.origin]}`}>
                {ORIGIN_LABEL[block.origin]}
              </span>
              {block.editable ? (
                <textarea
                  className="w-full rounded border border-slate-300 px-2 py-1 text-sm"
                  rows={Math.max(1, Math.ceil(block.text.length / 90))}
                  value={block.text}
                  aria-label={`Line ${index + 1}`}
                  onChange={(e) => edit(index, e.target.value)}
                />
              ) : (
                <p className="px-2 py-1 text-sm font-medium text-slate-900">{block.text}</p>
              )}
            </li>
          ))}
        </ul>
      </div>

      {questions.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-sm font-semibold text-slate-700">Application answers</h3>
          {questions.map((question, index) => (
            <label key={question.key} className="block text-xs font-medium text-slate-600">
              {question.question}
              <textarea
                className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
                rows={2}
                value={question.answer}
                onChange={(e) =>
                  setQuestions((list) =>
                    list.map((q, i) => (i === index ? { ...q, answer: e.target.value } : q)),
                  )
                }
              />
            </label>
          ))}
        </div>
      )}

      {inputs.length > 0 && (
        <div className="space-y-2" data-testid="needs-user-input">
          <h3 className="text-sm font-semibold text-slate-700">Only you can answer these</h3>
          <p className="text-xs text-slate-500">
            Salary, notice period, relocation and a start date are never guessed.
          </p>
          {inputs.map((input, index) => (
            <label key={input.key} className="block text-xs font-medium text-slate-600">
              {input.question}
              <input
                className="mt-1 w-full rounded border border-slate-300 px-2 py-1 text-sm"
                value={input.answer}
                onChange={(e) =>
                  setInputs((list) =>
                    list.map((q, i) => (i === index ? { ...q, answer: e.target.value } : q)),
                  )
                }
              />
            </label>
          ))}
        </div>
      )}

      {document.email_draft && (
        <div className="space-y-1 rounded border border-slate-200 bg-slate-50 p-3 text-sm" data-testid="email-draft">
          <p className="font-medium text-slate-800">Draft email to {document.email_draft.to}</p>
          <p className="text-xs text-slate-500">{document.email_draft.note}</p>
          <p className="text-slate-700">Subject: {document.email_draft.subject}</p>
          <pre className="whitespace-pre-wrap text-slate-700">{document.email_draft.body}</pre>
          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              className="text-blue-700 hover:underline"
              onClick={() =>
                navigator.clipboard?.writeText(
                  `To: ${document.email_draft!.to}\nSubject: ${document.email_draft!.subject}\n\n${document.email_draft!.body}`,
                )
              }
            >
              Copy
            </button>
            <a
              className="text-blue-700 hover:underline"
              href={`mailto:${document.email_draft.to}?subject=${encodeURIComponent(document.email_draft.subject)}&body=${encodeURIComponent(document.email_draft.body)}`}
            >
              Open in your mail app
            </a>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-3 border-t border-slate-200 pt-3">
        <button
          type="button"
          disabled={busy}
          className="rounded border border-slate-300 px-3 py-1.5 text-sm hover:bg-slate-50 disabled:opacity-60"
          onClick={() => run(() => onSave(document, blocks, questions, inputs))}
        >
          Save changes
        </button>
        <button
          type="button"
          disabled={busy}
          className="rounded bg-blue-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-800 disabled:opacity-60"
          onClick={() =>
            run(async () => {
              // Save first: approval writes the files from what is stored.
              await onSave(document, blocks, questions, inputs);
              await onApprove(document);
            })
          }
        >
          {approved ? "Approve again" : "Approve for download"}
        </button>
        {approved ? (
          <>
            <button type="button" className="text-sm text-blue-700 hover:underline" onClick={() => run(() => onDownload(document, "pdf"))}>
              Download PDF
            </button>
            <button type="button" className="text-sm text-blue-700 hover:underline" onClick={() => run(() => onDownload(document, "docx"))}>
              Download DOCX
            </button>
          </>
        ) : (
          <span className="text-xs text-slate-500">Approve it to download the PDF or DOCX.</span>
        )}
      </div>
    </section>
  );
}
