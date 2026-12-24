import { useState } from "react";
import { apiFetch } from "../../lib/api";
import { CATEGORY_BY_NAME, CATEGORIES, itemTitle } from "../../lib/profileItems";
import type { ItemData, ProfileItem, Resume } from "../../lib/types";
import { ItemCard, ItemDetails } from "./ItemCard";

type Resolution = "keep_existing" | "use_new" | "keep_both";

interface ReviewSectionProps {
  resumes: Resume[];
  items: ProfileItem[];
  onChanged: () => void;
}

export function ReviewSection({ resumes, items, onChanged }: ReviewSectionProps) {
  const [error, setError] = useState<string | null>(null);
  const pending = items.filter((i) => i.review_status === "needs_review");
  if (pending.length === 0) return null;
  const byId = new Map(items.map((i) => [i.id, i]));

  async function call(path: string, init: RequestInit) {
    setError(null);
    try {
      await apiFetch(path, init);
      onChanged();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const save = (item: ProfileItem) => async (data: ItemData) => {
    await apiFetch(`/profile-items/${item.id}`, { method: "PATCH", body: JSON.stringify({ data }) });
    onChanged();
  };
  const discard = (item: ProfileItem) => async () => {
    await apiFetch(`/profile-items/${item.id}`, { method: "DELETE" });
    onChanged();
  };
  const resolve = (item: ProfileItem, action: Resolution) =>
    call(`/profile-items/${item.id}/resolve`, { method: "POST", body: JSON.stringify({ action }) });

  const resumeIds = [...new Set(pending.map((i) => i.resume_id))];

  return (
    <section className="space-y-4 rounded-lg border border-amber-200 bg-amber-50/40 p-4" aria-labelledby="review-heading">
      <div>
        <h2 id="review-heading" className="text-lg font-semibold text-slate-900">Review what we found</h2>
        <p className="mt-1 text-sm text-slate-600">
          Check each item against your resume. Edit anything that is wrong, delete what doesn't belong, and confirm the rest.
          Nothing below is in your profile until you confirm it.
        </p>
      </div>
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}

      {resumeIds.map((resumeId) => {
        const resume = resumes.find((r) => r.id === resumeId);
        const fromResume = pending.filter((i) => i.resume_id === resumeId);
        const newCount = fromResume.filter((i) => !i.matches_item_id).length;
        return (
          <div key={resumeId ?? "none"} className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-slate-800">From {resume?.file_name ?? "a resume"}</h3>
              {newCount > 0 && resumeId && (
                <button
                  onClick={() =>
                    void call("/profile-items/confirm-all", { method: "POST", body: JSON.stringify({ resume_id: resumeId }) })
                  }
                  className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white"
                >
                  Confirm all {newCount} new item(s)
                </button>
              )}
            </div>

            {CATEGORIES.map((category) => {
              const list = fromResume.filter((i) => i.category === category.name);
              if (list.length === 0) return null;
              return (
                <div key={category.name}>
                  <h4 className="mb-1 text-xs font-semibold uppercase tracking-wide text-slate-500">{category.plural}</h4>
                  <ul className="space-y-2">
                    {list.map((item) => {
                      const existing = item.matches_item_id ? byId.get(item.matches_item_id) : undefined;
                      if (existing && item.change_type === "changed") {
                        return (
                          <li key={item.id} className="rounded-lg border border-amber-300 bg-white p-3" data-testid="changed-item">
                            <p className="text-sm font-medium text-slate-900">
                              {CATEGORY_BY_NAME[item.category].label} differs from your profile
                            </p>
                            <div className="mt-2 grid gap-3 sm:grid-cols-2">
                              <div className="rounded-md bg-slate-50 p-2">
                                <p className="text-xs font-semibold text-slate-500">In your profile now</p>
                                <p className="text-sm text-slate-800">{itemTitle(existing.category, existing.data)}</p>
                                <ItemDetails item={existing} />
                              </div>
                              <div className="rounded-md bg-amber-50 p-2">
                                <p className="text-xs font-semibold text-amber-700">In the new resume</p>
                                <p className="text-sm text-slate-800">{itemTitle(item.category, item.data)}</p>
                                <ItemDetails item={item} />
                              </div>
                            </div>
                            <div className="mt-2 flex flex-wrap gap-2">
                              <button onClick={() => void resolve(item, "keep_existing")} className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium">
                                Keep current
                              </button>
                              <button onClick={() => void resolve(item, "use_new")} className="rounded-md bg-slate-900 px-2.5 py-1 text-xs font-medium text-white">
                                Use new version
                              </button>
                              <button onClick={() => void resolve(item, "keep_both")} className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium">
                                Keep both
                              </button>
                            </div>
                          </li>
                        );
                      }
                      if (existing && item.change_type === "same") {
                        return (
                          <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white p-3 text-sm">
                            <span className="text-slate-700">
                              {itemTitle(item.category, item.data)} <span className="text-xs text-slate-500">(already in your profile)</span>
                            </span>
                            <span className="flex gap-2">
                              <button onClick={() => void resolve(item, "keep_existing")} className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium">
                                Skip duplicate
                              </button>
                              <button onClick={() => void resolve(item, "keep_both")} className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium">
                                Add anyway
                              </button>
                            </span>
                          </li>
                        );
                      }
                      return (
                        <ItemCard
                          key={item.id}
                          item={item}
                          onSave={save(item)}
                          onDelete={discard(item)}
                          actions={
                            <button
                              onClick={() => void call(`/profile-items/${item.id}/confirm`, { method: "POST" })}
                              className="rounded-md bg-emerald-700 px-2.5 py-1 text-xs font-medium text-white"
                            >
                              Confirm
                            </button>
                          }
                        />
                      );
                    })}
                  </ul>
                </div>
              );
            })}
          </div>
        );
      })}
    </section>
  );
}
