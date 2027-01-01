export interface Profile {
  id: string;
  user_id: string;
  full_name: string | null;
  phone: string | null;
  contact_email: string | null;
  location: string | null;
  headline: string | null;
  years_experience: number | null;
  links: string[];
}

export type ResumeStatus = "uploaded" | "processing" | "needs_review" | "completed" | "failed";

export interface ResumeStats {
  items_extracted?: number;
  items_dropped?: number;
  fields_cleared?: number;
  instructions_removed?: number;
  input_truncated?: boolean;
  truncated?: boolean;
}

export interface Resume {
  id: string;
  user_id: string;
  file_name: string;
  file_kind: "pdf" | "docx" | null;
  file_size: number | null;
  status: ResumeStatus;
  error_code: string | null;
  notice: string | null;
  message: string | null;
  can_retry: boolean;
  attempts: number;
  stats: ResumeStats;
  extracted_contact: { emails?: string[]; phones?: string[]; links?: string[] };
  processed_at: string | null;
  created_at: string | null;
}

export type ItemCategory =
  | "education"
  | "experience"
  | "internship"
  | "project"
  | "skill"
  | "certification"
  | "achievement";

export type ItemData = Record<string, string | string[]>;

export interface ProfileItem {
  id: string;
  user_id: string;
  resume_id: string | null;
  category: ItemCategory;
  data: ItemData;
  source_text: string | null;
  source: "resume" | "user";
  verified_status: "verified" | "user_entered" | "user_edited";
  review_status: "needs_review" | "confirmed";
  change_type: "new" | "same" | "changed" | null;
  matches_item_id: string | null;
  confirmed_at: string | null;
  created_at: string | null;
}

export type WorkMode = "onsite" | "remote" | "hybrid";
export type JobType = "full_time" | "internship" | "part_time" | "contract" | "apprenticeship";
export type ExperienceLevel = "fresher" | "0-1" | "1-3" | "3-5" | "5+";

export interface JobPreferences {
  roles: string[];
  locations: string[];
  work_modes: WorkMode[];
  job_types: JobType[];
  experience_level: ExperienceLevel | null;
  expected_salary_min: number | null;
  expected_salary_max: number | null;
  salary_currency: "INR";
  salary_period: "yearly" | "monthly";
}

export type JobCity = "pune" | "bengaluru" | "remote_india";
export type JobSource = "greenhouse" | "lever" | "ashby" | "schema_org" | "user_pasted";

export interface Job {
  id: string;
  source: JobSource | string;
  title: string;
  description: string | null;
  location: string | null;
  location_label: string | null;
  location_confirmed: boolean;
  locations: string[];
  cities: JobCity[];
  is_remote: boolean;
  employment_type: string | null;
  experience_level: "fresher" | "internship" | null;
  experience_evidence: string | null;
  department: string | null;
  salary: string | null;
  job_url: string | null;
  apply_url: string | null;
  posted_at: string | null;
  company_id: string | null;
  company_name: string | null;
  owner_user_id: string | null;
  status: "open" | "closed";
  first_seen_at: string | null;
  last_checked_at: string | null;
  closed_at: string | null;
  is_saved: boolean;
  is_mine: boolean;
  /** This user's own match for the job, when matching has been run. A score is
   *  how well the posting lines up with their profile, not a chance of being
   *  selected. */
  match_score: number | null;
  match_confidence: "high" | "medium" | "low" | null;
  not_interested: boolean;
}

export interface CompanyContact {
  id: string;
  company_id: string;
  contact_type: "email" | "phone" | "contact_form";
  purpose: "hiring" | "general";
  value: string;
  contact_name: string | null;
  source_url: string;
  last_verified_at: string | null;
}

export interface Company {
  id: string;
  name: string;
  domain: string | null;
  city: string | null;
  area: string | null;
  industry: string | null;
  industry_label: string | null;
  size_range: string | null;
  size_verified: boolean;
  size_label: string;
  company_type: "employer" | "training_institute" | "staffing_agency" | "unknown";
  company_type_label: string | null;
  company_type_evidence: string | null;
  company_type_source_url: string | null;
  size_evidence: string | null;
  size_source_url: string | null;
  description: string | null;
  website: string | null;
  careers_url: string | null;
  contact_form_url: string | null;
  pune_evidence_url: string | null;
  pune_evidence_text: string | null;
  last_verified_at: string | null;
  last_checked_at: string | null;
  contacts: CompanyContact[];
  hr_emails: string[];
  open_jobs: number;
}

export interface DiscoveryOptions {
  city: string;
  areas: string[];
  industries: { key: string; label: string }[];
  sizes: { key: string; label: string }[];
  search_available: boolean;
  runs_per_day: number;
}

export interface DiscoveryRun {
  id: string;
  city: string;
  areas: string[];
  industries: string[];
  sizes: string[];
  status: "queued" | "running" | "completed" | "failed";
  error_code: string | null;
  message: string | null;
  can_retry: boolean;
  searches_used: number;
  sites_checked: number;
  companies_found: number;
  companies_new: number;
  created_at: string | null;
  finished_at: string | null;
}

export interface DocumentBlock {
  text: string;
  item_id: string | null;
  category: string | null;
  /** code: copied from the profile. reworded: by AI, checked against its source
   *  item. original: the item's own words, used when a rewording was rejected.
   *  user: written by you. */
  origin: "code" | "reworded" | "original" | "user";
  editable: boolean;
  section: string | null;
}

export interface RejectedLine {
  text: string;
  item_id: string | null;
  reasons: string[];
}

export interface DocumentMissingSkill {
  name: string;
  source_text: string | null;
  kind: string | null;
}

export interface DocumentQuestion {
  key: string;
  question: string;
  answer: string;
  item_ids: string[];
  origin: string;
}

export interface UserInput {
  key: string;
  question: string;
  answer: string;
}

export interface EmailDraft {
  to: string;
  subject: string;
  body: string;
  source_url: string | null;
  note: string | null;
}

export interface GeneratedDocument {
  id: string;
  user_id: string;
  document_type: "resume" | "cover_letter" | "answers" | string;
  title: string | null;
  job_id: string | null;
  job_title: string | null;
  company_name: string | null;
  status: "draft" | "approved";
  blocks: DocumentBlock[];
  questions: DocumentQuestion[];
  missing_skills: DocumentMissingSkill[];
  rejected_lines: RejectedLine[];
  needs_user_input: UserInput[];
  advice: string[];
  hr_email: string | null;
  email_draft: EmailDraft | null;
  source_resume_id: string | null;
  llm_model: string | null;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  approved_at: string | null;
  docx_path: string | null;
  pdf_path: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export const APPLICATION_STATUSES = [
  "saved", "preparing", "ready_to_apply", "applied", "assessment", "interview",
  "offer", "selected", "rejected", "withdrawn",
] as const;

export type ApplicationStatus = (typeof APPLICATION_STATUSES)[number];

/** One entry of an application's history. Read only: the backend writes it. */
export interface ApplicationEvent {
  id: string;
  application_id: string;
  user_id: string;
  event_type: string;
  from_status: string | null;
  to_status: string | null;
  notes: string | null;
  happened_at: string | null;
  created_at: string | null;
}

export interface Application {
  id: string;
  user_id: string;
  job_id: string | null;
  company_id: string | null;
  status: ApplicationStatus;
  source: string;
  job_title: string | null;
  company_name: string | null;
  job_url: string | null;
  /** The job as it read when this was added, so the record survives the posting. */
  job_snapshot: Record<string, unknown>;
  notes: string | null;
  applied_on: string | null;
  deadline_on: string | null;
  interview_at: string | null;
  follow_up_on: string | null;
  resume_document_id: string | null;
  cover_letter_document_id: string | null;
  archived: boolean;
  created_at: string | null;
  updated_at: string | null;
  events: ApplicationEvent[];
}

export interface ApplicationSummary {
  total: number;
  active: number;
  closed: number;
  by_status: Record<string, number>;
  interviews: Application[];
  follow_ups: Application[];
  overdue: Application[];
  /** Today's date in India, so "due" means due where the user is. */
  today_ist: string;
  statuses: { value: string; label: string }[];
}

/** Open-job counts per city, kept apart by whether the posting named a
 *  location. `company_only` is never added into `confirmed`. */
export interface JobCityCount {
  confirmed: number;
  company_only: number;
  fresher: { confirmed: number; company_only: number };
  internship: { confirmed: number; company_only: number };
}

export interface JobCounts {
  open: number;
  cities: Record<string, JobCityCount>;
}

export interface MatchReason {
  part: "required_skills" | "experience" | "semantic" | "location" | "education" | string;
  score: number | null;
  detail: string;
  evidence: Record<string, unknown>[];
}

/** A skill the posting asks for and the profile holds, linked to both. */
export interface MatchingSkill {
  name: string;
  as_written: string | null;
  profile_item_id: string | null;
  source_text: string | null;
}

export interface MissingSkill {
  name: string;
  source_text: string | null;
}

/** A skill the posting asks for that is only related to one the user has.
 *  It is never counted as the skill itself. */
export interface RelatedSkill {
  name: string;
  you_have: string[];
  profile_item_id: string | null;
  source_text: string | null;
}

/** A scored job. `location_match` is kept apart from the score: `company_only`
 *  means the city came from the company record, not from the posting. */
export interface JobMatch {
  id: string;
  user_id: string;
  job_id: string;
  score: number | null;
  confidence: "high" | "medium" | "low";
  location_match: "confirmed" | "company_only" | "none" | "unknown";
  location_fit: string | null;
  experience_fit: string | null;
  role_fit: "exact" | "related" | "unrelated" | "unknown" | null;
  role_family: string | null;
  senior_for_fresher: boolean;
  matching_skills: MatchingSkill[];
  missing_skills: MissingSkill[];
  related_skills: RelatedSkill[];
  summary: string | null;
  semantic_similarity: number | null;
  weights: Record<string, number>;
  reasons: MatchReason[];
  missing_information: string[];
  embedding_model: string | null;
  not_interested: boolean;
  computed_at: string | null;
  score_meaning: string;
  job: Partial<Job> | null;
}

/** What to put in front of the user. `needs_roles` means they have saved no
 *  roles, so nothing is recommended until they say what work they want. */
export interface Recommendations {
  needs_roles: boolean;
  recommended: JobMatch[];
  not_enough_details: JobMatch[];
  families: string[];
  message: string | null;
}

export interface MatchRunSummary {
  jobs_considered: number;
  jobs_filtered_out: number;
  jobs_scored: number;
  shortlisted: number;
  read_by_llm: number;
  read_from_cache: number;
  read_by_code: number;
  llm_input_tokens: number;
  llm_output_tokens: number;
  jobs_embedded: number;
  profile_embedded: boolean;
  budget_stopped: string | null;
  seconds: number;
  confidence: Record<string, number>;
  location_match: Record<string, number>;
  role_fit: Record<string, number>;
  roles_from_code: number;
  roles_from_llm: number;
  roles_from_cache: number;
  roles_unknown: number;
  embedding_model: string;
  weights: Record<string, number>;
  score_meaning: string;
}

/** One message in a chat. `cards` are rows from the database, rendered as
 *  cards: a job, company, score, link or count is never taken from the
 *  assistant's text. */
export interface ChatMessage {
  id: string;
  chat_id: string;
  user_id: string;
  role: "user" | "assistant" | "tool" | "system";
  content: string;
  cards: Record<string, unknown>[];
  tool_name: string | null;
  tool_args: Record<string, unknown> | null;
  created_at: string | null;
}

/** Something the assistant proposed. It runs only when the user confirms. */
export interface PendingAction {
  id: string;
  chat_id: string;
  tool_name: string;
  arguments: Record<string, unknown>;
  summary: string;
  status: string;
  created_at: string | null;
}

export interface Chat {
  id: string;
  user_id: string;
  title: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface ChatWithMessages extends Chat {
  messages: ChatMessage[];
  pending: PendingAction | null;
}

export interface TurnResponse {
  chat_id: string;
  messages: ChatMessage[];
  pending: PendingAction | null;
  reply: string;
  stopped: string | null;
  input_tokens: number;
  output_tokens: number;
}
