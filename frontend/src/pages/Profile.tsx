import { useCallback, useEffect, useState } from "react";
import { BasicInfoForm, type ContactSuggestion } from "../components/profile/BasicInfoForm";
import { ItemsSection } from "../components/profile/ItemsSection";
import { PreferencesForm } from "../components/profile/PreferencesForm";
import { ResumeSection } from "../components/profile/ResumeSection";
import { ReviewSection } from "../components/profile/ReviewSection";
import { apiFetch } from "../lib/api";
import type { Profile as ProfileType, ProfileItem, Resume } from "../lib/types";

const POLL_MS = 2000;

export function Profile() {
  const [profile, setProfile] = useState<ProfileType | null | undefined>(undefined);
  const [resumes, setResumes] = useState<Resume[] | null>(null);
  const [items, setItems] = useState<ProfileItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [suggestion, setSuggestion] = useState<ContactSuggestion | null>(null);

  const loadResumesAndItems = useCallback(async () => {
    try {
      const [nextResumes, nextItems] = await Promise.all([
        apiFetch<Resume[]>("/resumes"),
        apiFetch<ProfileItem[]>("/profile-items"),
      ]);
      setResumes(nextResumes);
      setItems(nextItems);
    } catch (err) {
      setError((err as Error).message);
    }
  }, []);

  useEffect(() => {
    apiFetch<ProfileType | null>("/profiles/me")
      .then(setProfile)
      .catch((err: Error) => setError(err.message));
    void loadResumesAndItems();
  }, [loadResumesAndItems]);

  // Poll while a resume is being processed in the background.
  const processing = resumes?.some((r) => r.status === "uploaded" || r.status === "processing") ?? false;
  useEffect(() => {
    if (!processing) return;
    const timer = window.setInterval(() => void loadResumesAndItems(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [processing, loadResumesAndItems]);

  if (error) {
    return (
      <div className="space-y-2">
        <h1 className="text-2xl font-semibold text-slate-900">Profile</h1>
        <p role="alert" className="text-sm text-red-600">Could not load your profile: {error}</p>
        <button onClick={() => window.location.reload()} className="rounded-md border border-slate-300 px-3 py-1.5 text-sm">
          Try again
        </button>
      </div>
    );
  }

  const loading = profile === undefined || resumes === null || items === null;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold text-slate-900">Profile</h1>
      {loading ? (
        <p className="text-sm text-slate-500">Loading...</p>
      ) : (
        <>
          <ResumeSection
            resumes={resumes}
            onChanged={() => void loadResumesAndItems()}
            onUseContact={(kind, value) => setSuggestion({ kind, value, nonce: Date.now() })}
          />
          <ReviewSection resumes={resumes} items={items} onChanged={() => void loadResumesAndItems()} />
          <BasicInfoForm profile={profile} suggestion={suggestion} onSaved={setProfile} />
          <ItemsSection items={items} onChanged={() => void loadResumesAndItems()} />
          <PreferencesForm />
        </>
      )}
    </div>
  );
}
