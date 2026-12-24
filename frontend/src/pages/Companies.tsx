import { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
import type { Company } from "../lib/types";
import { EmptyState } from "../components/EmptyState";

export function Companies() {
  const [companies, setCompanies] = useState<Company[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<Company[]>("/companies")
      .then(setCompanies)
      .catch((err: Error) => setError(err.message));
  }, []);

  if (error) {
    return <p className="text-sm text-red-600">Could not load companies: {error}</p>;
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Companies</h1>

      {companies === null ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : companies.length === 0 ? (
        <EmptyState
          title="No companies yet"
          description="Verified company profiles will appear here as they're added."
        />
      ) : (
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {companies.map((company) => (
            <li key={company.id} className="rounded-lg border border-slate-200 bg-white p-4">
              <p className="font-medium text-slate-900">{company.name}</p>
              {(company.city || company.area) && (
                <p className="text-sm text-slate-500">{[company.area, company.city].filter(Boolean).join(", ")}</p>
              )}
              {company.industry && <p className="text-sm text-slate-500">{company.industry}</p>}
              {company.website && (
                <a
                  href={company.website}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-2 inline-block text-sm text-blue-600 hover:underline"
                >
                  Website
                </a>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
