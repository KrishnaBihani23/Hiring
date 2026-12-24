import { useEffect, useState, type FormEvent } from "react";
import { apiFetch } from "../../lib/api";
import type { Profile } from "../../lib/types";
import { inputClass } from "./ItemForm";

export interface ContactSuggestion {
  kind: "email" | "phone" | "link";
  value: string;
  nonce: number;
}

interface BasicInfoFormProps {
  profile: Profile | null;
  suggestion: ContactSuggestion | null;
  onSaved: (profile: Profile) => void;
}

interface FormState {
  full_name: string;
  headline: string;
  location: string;
  phone: string;
  contact_email: string;
  years_experience: string;
  links: string;
}

function fromProfile(profile: Profile | null): FormState {
  return {
    full_name: profile?.full_name ?? "",
    headline: profile?.headline ?? "",
    location: profile?.location ?? "",
    phone: profile?.phone ?? "",
    contact_email: profile?.contact_email ?? "",
    years_experience: profile?.years_experience?.toString() ?? "",
    links: (profile?.links ?? []).join("\n"),
  };
}

export function BasicInfoForm({ profile, suggestion, onSaved }: BasicInfoFormProps) {
  const [form, setForm] = useState<FormState>(() => fromProfile(profile));
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => setForm(fromProfile(profile)), [profile]);

  // "Use email/phone/link" from a resume fills the form; the user still saves.
  useEffect(() => {
    if (!suggestion) return;
    setForm((current) => {
      if (suggestion.kind === "email") return { ...current, contact_email: suggestion.value };
      if (suggestion.kind === "phone") return { ...current, phone: suggestion.value };
      const links = current.links.split("\n").map((l) => l.trim()).filter(Boolean);
      return links.includes(suggestion.value) ? current : { ...current, links: [...links, suggestion.value].join("\n") };
    });
    setMessage({ ok: true, text: "Added from your resume. Click Save to keep it." });
  }, [suggestion]);

  async function save(event: FormEvent) {
    event.preventDefault();
    const years = form.years_experience.trim();
    if (years && !/^\d{1,2}$/.test(years)) {
      setMessage({ ok: false, text: "Years of experience must be a whole number." });
      return;
    }
    setSaving(true);
    setMessage(null);
    try {
      const saved = await apiFetch<Profile>("/profiles/me", {
        method: "PUT",
        body: JSON.stringify({
          full_name: form.full_name.trim(),
          headline: form.headline.trim(),
          location: form.location.trim(),
          phone: form.phone.trim(),
          contact_email: form.contact_email.trim(),
          years_experience: years ? Number(years) : null,
          links: form.links.split("\n").map((l) => l.trim()).filter(Boolean),
        }),
      });
      onSaved(saved);
      setMessage({ ok: true, text: "Saved." });
    } catch (err) {
      setMessage({ ok: false, text: (err as Error).message });
    } finally {
      setSaving(false);
    }
  }

  const field = (name: keyof FormState, label: string, props: Record<string, string> = {}) => (
    <div>
      <label htmlFor={`profile-${name}`} className="block text-sm font-medium text-slate-700">{label}</label>
      <input
        id={`profile-${name}`}
        value={form[name]}
        onChange={(e) => setForm({ ...form, [name]: e.target.value })}
        className={inputClass}
        {...props}
      />
    </div>
  );

  return (
    <form onSubmit={(e) => void save(e)} className="space-y-3 rounded-lg border border-slate-200 bg-white p-4" aria-label="Basic details">
      <h2 className="text-lg font-semibold text-slate-900">Basic details</h2>
      {profile === null && <p className="text-sm text-slate-500">You haven't set up your profile yet - fill it in below.</p>}
      <div className="grid gap-3 sm:grid-cols-2">
        {field("full_name", "Full name", { autoComplete: "name", maxLength: "200" })}
        {field("headline", "Headline", { placeholder: "e.g. Final-year CS student looking for SDE roles", maxLength: "300" })}
        {field("location", "Location", { placeholder: "e.g. Bengaluru, India", maxLength: "200" })}
        {field("years_experience", "Years of experience", { inputMode: "numeric", placeholder: "0" })}
        {field("contact_email", "Contact email", { type: "email", autoComplete: "email", maxLength: "254" })}
        {field("phone", "Phone", { type: "tel", autoComplete: "tel", maxLength: "40" })}
      </div>
      <div>
        <label htmlFor="profile-links" className="block text-sm font-medium text-slate-700">Links (one per line)</label>
        <textarea
          id="profile-links"
          rows={3}
          value={form.links}
          onChange={(e) => setForm({ ...form, links: e.target.value })}
          placeholder="https://github.com/your-name"
          className={inputClass}
        />
      </div>
      {message && <p className={`text-sm ${message.ok ? "text-emerald-700" : "text-red-600"}`}>{message.text}</p>}
      <button type="submit" disabled={saving} className="rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
        {saving ? "Saving..." : "Save details"}
      </button>
    </form>
  );
}
