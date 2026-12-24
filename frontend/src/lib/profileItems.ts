// Mirrors backend/app/profile_items/categories.py (fields per category).
import type { ItemCategory, ItemData } from "./types";

export interface FieldSpec {
  name: string;
  label: string;
  list?: boolean;
  long?: boolean;
  placeholder?: string;
}

export interface CategorySpec {
  name: ItemCategory;
  label: string;
  plural: string;
  required: string;
  fields: FieldSpec[];
}

const dates: FieldSpec[] = [
  { name: "start_date", label: "Start", placeholder: "e.g. Jun 2023" },
  { name: "end_date", label: "End", placeholder: "e.g. Present" },
];

export const CATEGORIES: CategorySpec[] = [
  {
    name: "education", label: "Education", plural: "Education", required: "institution",
    fields: [
      { name: "institution", label: "Institution" },
      { name: "degree", label: "Degree", placeholder: "e.g. B.Tech" },
      { name: "field_of_study", label: "Field of study" },
      ...dates,
      { name: "grade", label: "Grade", placeholder: "e.g. 8.6 CGPA" },
      { name: "location", label: "Location" },
    ],
  },
  {
    name: "experience", label: "Job", plural: "Work experience", required: "organization",
    fields: [
      { name: "organization", label: "Company" },
      { name: "title", label: "Job title" },
      { name: "location", label: "Location" },
      ...dates,
      { name: "description", label: "What you did", long: true },
    ],
  },
  {
    name: "internship", label: "Internship", plural: "Internships", required: "organization",
    fields: [
      { name: "organization", label: "Company" },
      { name: "title", label: "Role" },
      { name: "location", label: "Location" },
      ...dates,
      { name: "description", label: "What you did", long: true },
    ],
  },
  {
    name: "project", label: "Project", plural: "Projects", required: "name",
    fields: [
      { name: "name", label: "Project name" },
      { name: "role", label: "Your role" },
      { name: "technologies", label: "Technologies (comma separated)", list: true },
      { name: "url", label: "Link" },
      ...dates,
      { name: "description", label: "Description", long: true },
    ],
  },
  { name: "skill", label: "Skill", plural: "Skills", required: "name", fields: [{ name: "name", label: "Skill" }] },
  {
    name: "certification", label: "Certification", plural: "Certifications", required: "name",
    fields: [
      { name: "name", label: "Certification" },
      { name: "issuer", label: "Issued by" },
      { name: "date", label: "Date" },
      { name: "credential_id", label: "Credential ID" },
      { name: "url", label: "Link" },
    ],
  },
  {
    name: "achievement", label: "Achievement", plural: "Achievements", required: "title",
    fields: [
      { name: "title", label: "Achievement" },
      { name: "date", label: "Date" },
      { name: "description", label: "Details", long: true },
    ],
  },
];

export const CATEGORY_BY_NAME = Object.fromEntries(CATEGORIES.map((c) => [c.name, c])) as Record<
  ItemCategory,
  CategorySpec
>;

export function emptyData(category: CategorySpec): ItemData {
  return Object.fromEntries(category.fields.map((f) => [f.name, f.list ? [] : ""]));
}

export function itemTitle(category: ItemCategory, data: ItemData): string {
  const spec = CATEGORY_BY_NAME[category];
  const main = String(data[spec.required] ?? "");
  const second = category === "education" ? data.degree : category === "skill" ? "" : data.title ?? data.issuer;
  return [main, second].filter((v) => typeof v === "string" && v).join(" - ") || "(untitled)";
}

export function fieldValue(value: string | string[] | undefined): string {
  return Array.isArray(value) ? value.join(", ") : value ?? "";
}
