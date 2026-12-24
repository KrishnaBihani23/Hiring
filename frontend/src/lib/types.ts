export interface Profile {
  id: string;
  user_id: string;
  full_name: string | null;
  phone: string | null;
  location: string | null;
  headline: string | null;
  years_experience: number | null;
}

export interface Resume {
  id: string;
  user_id: string;
  file_path: string;
  file_name: string;
  content_type: string | null;
  is_primary: boolean;
  created_at: string | null;
}

export interface Job {
  id: string;
  source: string;
  title: string;
  description: string | null;
  location: string | null;
  employment_type: string | null;
  salary: string | null;
  job_url: string | null;
  apply_url: string | null;
  posted_at: string | null;
  company_id: string | null;
  owner_user_id: string | null;
}

export interface Company {
  id: string;
  name: string;
  domain: string | null;
  city: string | null;
  area: string | null;
  industry: string | null;
  size_range: string | null;
  website: string | null;
  careers_url: string | null;
}

export interface GeneratedDocument {
  id: string;
  document_type: string;
  title: string | null;
  created_at: string | null;
}

export interface Application {
  id: string;
  job_id: string;
  status: string;
  notes: string | null;
  created_at: string | null;
}
