import { useEffect, useState } from "react";
import { apiFetch } from "../lib/api";
import type { Profile as ProfileType, Resume } from "../lib/types";
import { EmptyState } from "../components/EmptyState";

export function Profile() {
  const [profile, setProfile] = useState<ProfileType | null | undefined>(undefined);
  const [resumes, setResumes] = useState<Resume[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const [fullName, setFullName] = useState("");
  const [headline, setHeadline] = useState("");
  const [location, setLocation] = useState("");

  function load() {
    apiFetch<ProfileType | null>("/profiles/me")
      .then((data) => {
        setProfile(data);
        setFullName(data?.full_name ?? "");
        setHeadline(data?.headline ?? "");
        setLocation(data?.location ?? "");
      })
      .catch((err: Error) => setError(err.message));
    apiFetch<Resume[]>("/resumes")
      .then(setResumes)
      .catch((err: Error) => setError(err.message));
  }

  useEffect(load, []);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    try {
      await apiFetch<ProfileType>("/profiles/me", {
        method: "PUT",
        body: JSON.stringify({ full_name: fullName, headline, location }),
      });
      load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setSaving(false);
    }
  }

  async function handleResumeUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const formData = new FormData();
    formData.append("file", file);
    try {
      await apiFetch<Resume>("/resumes", { method: "POST", body: formData });
      load();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (error) {
    return <p className="text-sm text-red-600">Could not load your profile: {error}</p>;
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Profile</h1>
      {profile === null && (
        <p className="text-sm text-slate-500">You haven't set up your profile yet - fill it in below.</p>
      )}

      <form onSubmit={handleSave} className="space-y-3 rounded-lg border border-slate-200 bg-white p-4">
        <div>
          <label className="block text-sm font-medium text-slate-700">Full name</label>
          <input
            value={fullName}
            onChange={(e) => setFullName(e.target.value)}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700">Headline</label>
          <input
            value={headline}
            onChange={(e) => setHeadline(e.target.value)}
            placeholder="e.g. Final-year CS student looking for SDE roles"
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <div>
          <label className="block text-sm font-medium text-slate-700">Location</label>
          <input
            value={location}
            onChange={(e) => setLocation(e.target.value)}
            placeholder="e.g. Bengaluru, India"
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
          />
        </div>
        <button
          type="submit"
          disabled={saving}
          className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
        >
          {saving ? "Saving..." : "Save profile"}
        </button>
      </form>

      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-semibold text-slate-900">Resumes</h2>
          <label className="cursor-pointer rounded-md border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50">
            Upload resume
            <input type="file" accept=".pdf,.doc,.docx" className="hidden" onChange={handleResumeUpload} />
          </label>
        </div>

        {resumes === null ? (
          <p className="text-sm text-slate-500">Loading...</p>
        ) : resumes.length === 0 ? (
          <EmptyState title="No resumes yet" description="Upload a PDF or Word resume to get started." />
        ) : (
          <ul className="space-y-2">
            {resumes.map((resume) => (
              <li
                key={resume.id}
                className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm"
              >
                <span className="text-slate-800">{resume.file_name}</span>
                {resume.is_primary && <span className="text-xs text-slate-500">Primary</span>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
