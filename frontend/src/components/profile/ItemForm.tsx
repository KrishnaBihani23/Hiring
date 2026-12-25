import { useState, type FormEvent } from "react";
import { CATEGORY_BY_NAME, fieldValue, requiredFields } from "../../lib/profileItems";
import type { ItemCategory, ItemData } from "../../lib/types";

interface ItemFormProps {
  category: ItemCategory;
  initial: ItemData;
  submitLabel: string;
  onSubmit: (data: ItemData) => Promise<void>;
  onCancel: () => void;
}

export const inputClass = "mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm";

export function ItemForm({ category, initial, submitLabel, onSubmit, onCancel }: ItemFormProps) {
  const spec = CATEGORY_BY_NAME[category];
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(spec.fields.map((f) => [f.name, fieldValue(initial[f.name])])),
  );
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const needed = requiredFields(spec);
    if (!needed.some((name) => values[name]?.trim())) {
      const labels = needed.map((name) => `"${spec.fields.find((f) => f.name === name)?.label}"`);
      setError(`Please fill in ${labels.join(" or ")}.`);
      return;
    }
    const data: ItemData = {};
    for (const field of spec.fields) {
      const raw = values[field.name] ?? "";
      data[field.name] = field.list
        ? raw.split(",").map((part) => part.trim()).filter(Boolean)
        : raw.trim();
    }
    setSaving(true);
    setError(null);
    try {
      await onSubmit(data);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form onSubmit={(e) => void handleSubmit(e)} className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        {spec.fields.map((field) => (
          <div key={field.name} className={field.long ? "sm:col-span-2" : undefined}>
            <label className="block text-xs font-medium text-slate-600" htmlFor={`${category}-${field.name}`}>
              {field.label}
              {requiredFields(spec).length === 1 && field.name === spec.required && " *"}
            </label>
            {field.long ? (
              <textarea
                id={`${category}-${field.name}`}
                rows={3}
                value={values[field.name]}
                onChange={(e) => setValues({ ...values, [field.name]: e.target.value })}
                className={inputClass}
                maxLength={2000}
              />
            ) : (
              <input
                id={`${category}-${field.name}`}
                value={values[field.name]}
                placeholder={field.placeholder}
                onChange={(e) => setValues({ ...values, [field.name]: e.target.value })}
                className={inputClass}
                maxLength={field.list ? 2000 : 300}
              />
            )}
          </div>
        ))}
      </div>
      {error && <p className="text-sm text-red-600">{error}</p>}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={saving}
          className="rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
        >
          {saving ? "Saving..." : submitLabel}
        </button>
        <button type="button" onClick={onCancel} className="rounded-md border border-slate-300 px-3 py-1.5 text-sm">
          Cancel
        </button>
      </div>
    </form>
  );
}
