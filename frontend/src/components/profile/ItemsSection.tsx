import { useState } from "react";
import { ApiError, apiFetch } from "../../lib/api";
import { CATEGORIES, emptyData } from "../../lib/profileItems";
import type { ItemCategory, ItemData, ProfileItem } from "../../lib/types";
import { ItemCard } from "./ItemCard";
import { ItemForm } from "./ItemForm";

interface ItemsSectionProps {
  items: ProfileItem[];
  onChanged: () => void;
}

export function ItemsSection({ items, onChanged }: ItemsSectionProps) {
  const [adding, setAdding] = useState<ItemCategory | null>(null);
  const confirmed = items.filter((i) => i.review_status === "confirmed");

  const save = (item: ProfileItem) => async (data: ItemData) => {
    await apiFetch(`/profile-items/${item.id}`, { method: "PATCH", body: JSON.stringify({ data }) });
    onChanged();
  };

  const remove = (item: ProfileItem) => async () => {
    // Confirmed items are only deleted after an explicit "yes".
    if (!window.confirm("You confirmed this item. Delete it from your profile?")) return;
    try {
      await apiFetch(`/profile-items/${item.id}?confirm_delete=true`, { method: "DELETE" });
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) throw err;
    }
    onChanged();
  };

  async function add(category: ItemCategory, data: ItemData) {
    await apiFetch("/profile-items", { method: "POST", body: JSON.stringify({ category, data }) });
    setAdding(null);
    onChanged();
  }

  return (
    <section className="space-y-4" aria-labelledby="items-heading">
      <div>
        <h2 id="items-heading" className="text-lg font-semibold text-slate-900">Your profile details</h2>
        <p className="mt-1 text-sm text-slate-600">
          Confirmed details only. Later, generated resumes and applications will use only what is listed here.
        </p>
      </div>
      {CATEGORIES.map((category) => {
        const list = confirmed.filter((i) => i.category === category.name);
        return (
          <div key={category.name} className="rounded-lg border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-slate-800">{category.plural}</h3>
              {adding !== category.name && (
                <button
                  onClick={() => setAdding(category.name)}
                  className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700"
                >
                  Add {category.label.toLowerCase()}
                </button>
              )}
            </div>
            {adding === category.name && (
              <div className="mt-3 rounded-md border border-slate-200 p-3">
                <ItemForm
                  category={category.name}
                  initial={emptyData(category)}
                  submitLabel={`Add ${category.label.toLowerCase()}`}
                  onCancel={() => setAdding(null)}
                  onSubmit={(data) => add(category.name, data)}
                />
              </div>
            )}
            {list.length === 0 && adding !== category.name ? (
              <p className="mt-2 text-sm text-slate-500">Nothing added yet.</p>
            ) : (
              <ul className="mt-3 space-y-2">
                {list.map((item) => (
                  <ItemCard key={item.id} item={item} onSave={save(item)} onDelete={remove(item)} />
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </section>
  );
}
