// Builds LinkedIn search links only. The app never fetches, scrapes or
// automates LinkedIn: these open in the user's own browser.
import type { JobCity } from "./types";

const LOCATIONS: Record<JobCity, string> = {
  pune: "Pune, Maharashtra, India",
  bengaluru: "Bengaluru, Karnataka, India",
  remote_india: "India",
};

export interface LinkedInJobSearch {
  role: string;
  city?: JobCity | "";
  experience?: "fresher" | "internship" | "";
  pastWeekOnly?: boolean;
}

export function linkedInJobSearchUrl({ role, city, experience, pastWeekOnly = true }: LinkedInJobSearch): string {
  const params = new URLSearchParams();
  if (role.trim()) params.set("keywords", role.trim());
  params.set("location", city ? LOCATIONS[city] : "India");
  // f_E: 1 = internship, 2 = entry level
  if (experience === "internship") params.set("f_E", "1");
  if (experience === "fresher") params.set("f_E", "2");
  // f_WT: 2 = remote
  if (city === "remote_india") params.set("f_WT", "2");
  if (pastWeekOnly) params.set("f_TPR", "r604800");
  return `https://www.linkedin.com/jobs/search/?${params.toString()}`;
}

export function linkedInRecruiterSearchUrl(companyName: string): string {
  const keywords = `"${companyName.trim()}" (recruiter OR "talent acquisition" OR HR)`;
  return `https://www.linkedin.com/search/results/people/?${new URLSearchParams({ keywords }).toString()}`;
}
