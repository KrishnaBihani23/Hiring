import { useState, type ReactNode } from "react";
import { CATEGORY_BY_NAME, fieldValue, itemTitle } from "../../lib/profileItems";
import type { ItemData, ProfileItem } from "../../lib/types";
import { ItemForm } from "./ItemForm";

const VERIFIED_LABEL: Record<ProfileItem["verified_status"], string> = {
  verified: "Found in resume",
  user_edited: "Edited by you",
  user_entered: "Added by you",
};

export function ItemDetails({ item, data }: { item: ProfileItem; data?: ItemData }) {
  const spec = CATEGORY_BY_NAME[item.category];
  const values = data ?? item.data;
  const rows = spec.fields.filter((f) => f.name !== spec.required && fieldValue(values[f.name]));
  if (rows.length === 0) return null;
  return (
    <dl className="mt-1 grid gap-x-4 gap-y-0.5 text-xs text-slate-600 sm:grid-cols-[auto,1fr]">
      {rows.map((field) => (
        <div key={field.name} className="contents">
          <dt className="font-medium text-slate-500">{field.label}</dt>
          <dd className="whitespace-pre-wrap break-words">{fieldValue(values[field.name])}</dd>
        </div>
      ))}
    </dl>
  );
}

interface ItemCardProps {
  item: ProfileItem;
  onSave: (data: ItemData) => Promise<void>;
  onDelete: () => Promise<void>;
  actions?: ReactNode;
}

export function ItemCard({ item, onSave, onDelete, actions }: ItemCardProps) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  if (editing) {
    return (
      <li className="rounded-lg border border-slate-300 bg-white p-3">
        <ItemForm
          category={item.category}
          initial={item.data}
          submitLabel="Save"
          onCancel={() => setEditing(false)}
          onSubmit={async (data) => {
            await onSave(data);
            setEditing(false);
          }}
        />
      </li>
    );
  }

  return (
    <li className="rounded-lg border border-slate-200 bg-white p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <p className="break-words text-sm font-medium text-slate-900">{itemTitle(item.category, item.data)}</p>
          <ItemDetails item={item} />
          {item.source_text && (
            <blockquote className="mt-2 border-l-2 border-slate-200 pl-2 text-xs italic text-slate-500">
              From your resume: "{item.source_text}"
            </blockquote>
          )}
        </div>
        <span
          className={`shrink-0 rounded-full px-2 py-0.5 text-xs ${
            item.verified_status === "verified" ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-600"
          }`}
        >
          {VERIFIED_LABEL[item.verified_status]}
        </span>
      </div>
      {error && <p className="mt-2 text-sm text-red-600">{error}</p>}
      <div className="mt-2 flex flex-wrap gap-2">
        {actions}
        <button
          disabled={busy}
          onClick={() => setEditing(true)}
          className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700"
        >
          Edit
        </button>
        <button
          disabled={busy}
          onClick={() => void run(onDelete)}
          className="rounded-md border border-red-200 px-2.5 py-1 text-xs font-medium text-red-700"
        >
          Delete
        </button>
      </div>
    </li>
  );
}
