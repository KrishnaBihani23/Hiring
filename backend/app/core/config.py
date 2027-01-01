from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> parents[3] is the project root (the
# directory that holds backend/, frontend/ and supabase/). Resolved from
# this file's own location so it works regardless of the process's
# current working directory.
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_ROOT_ENV_FILE = _PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    # Real process environment variables still take priority over the
    # .env file - that is pydantic-settings' default behavior.
    model_config = SettingsConfigDict(env_file=_ROOT_ENV_FILE, extra="ignore")

    environment: str = "development"
    log_level: str = "INFO"
    # Per-IP, per-minute, in-process - see app/core/middleware.py.
    rate_limit_per_minute: int = 120

    supabase_url: str = ""
    supabase_anon_key: str = ""
    supabase_service_role_key: str = ""
    supabase_jwt_aud: str = "authenticated"
    supabase_jwt_issuer: str = ""
    supabase_jwks_url: str = ""
    supabase_resume_bucket: str = "resumes"

    backend_cors_origins: str = "http://localhost:5173"

    # --- LLM (any OpenAI-compatible chat completions API) ---
    # Leave LLM_API_KEY empty to run without AI: uploads still work, contact
    # details are still found by code, and everything else is entered by hand.
    llm_base_url: str = ""
    llm_model: str = ""
    llm_api_key: str = ""
    # "json_schema" (strict structured output) or "json_object" for providers
    # that only support JSON mode. Output is validated by code either way.
    llm_response_format: str = "json_schema"
    llm_timeout_seconds: float = 60.0
    llm_max_retries: int = 2
    llm_max_input_chars: int = 24000
    llm_max_output_tokens: int = 4000
    llm_daily_limit_per_user: int = 10
    # Optional, only used to report cost per resume (USD per 1M tokens).
    llm_input_cost_per_mtok: float = 0.0
    llm_output_cost_per_mtok: float = 0.0

    # --- Resume processing worker ---
    resume_worker_enabled: bool = True
    resume_worker_poll_seconds: float = 2.0
    # A resume stuck in "processing" longer than this (server restarted
    # mid-way) is picked up again. Must exceed the worst-case processing time.
    resume_stale_after_seconds: int = 600
    resume_max_attempts: int = 3
    resume_extract_timeout_seconds: float = 30.0

    # --- Company discovery (web search + reading company websites) ---
    # Leave TAVILY_API_KEY empty to run without web search: rechecks of known
    # companies and job refreshes still run, new discovery runs fail clearly.
    tavily_api_key: str = ""
    search_timeout_seconds: float = 20.0
    search_max_retries: int = 2
    search_results_per_query: int = 10
    discovery_worker_enabled: bool = True
    discovery_poll_seconds: float = 5.0
    discovery_stale_after_seconds: int = 1800
    discovery_max_attempts: int = 3
    discovery_searches_per_run: int = 12
    discovery_max_sites_per_run: int = 40
    discovery_daily_search_limit: int = 150  # Tavily credits per day, all users
    # One AI budget per area, per day, across all users. Background work
    # (discovery, jobs) can never spend the user budget - see core/budget.py.
    # The *_cost limits are used only if LLM_*_COST_PER_MTOK are set.
    user_daily_llm_token_limit: int = 300_000
    user_daily_llm_cost_limit_usd: float = 0.50
    discovery_daily_llm_token_limit: int = 300_000
    discovery_daily_llm_cost_limit_usd: float = 0.50
    jobs_daily_llm_token_limit: int = 200_000
    jobs_daily_llm_cost_limit_usd: float = 0.35
    discovery_user_runs_per_day: int = 3
    # Matching. Scoring itself is code; the model is used only to read the
    # requirements out of shortlisted postings, inside the jobs AI budget.
    matching_max_jobs_per_run: int = 500
    matching_runs_per_user_per_day: int = 20
    # How many of the filtered jobs get a full read, best similarity first.
    matching_shortlist_size: int = 40
    matching_llm_max_input_chars: int = 6000
    matching_llm_max_output_tokens: int = 700
    # Score weights, out of 100. Change them here, not in code.
    matching_weight_required_skills: int = 35
    matching_weight_role: int = 15
    matching_weight_semantic: int = 15
    matching_weight_experience: int = 15
    matching_weight_location: int = 15
    matching_weight_education: int = 5
    # Within the skills part: what a posting requires counts for more than
    # what it merely prefers.
    matching_required_skill_share: float = 0.8
    # Role families: how many titles go to the model in one request, and how
    # many requests one run may make.
    matching_role_batch_size: int = 40
    matching_role_batches_per_run: int = 6
    matching_role_max_output_tokens: int = 1500
    # A clear experience gap (this many years or more beyond what the user
    # has) holds the score down, whatever else fits.
    matching_experience_gap_years: float = 2.0
    # A level read from a title ("Senior", "Principal", "Manager") is weaker
    # evidence than a stated year count, so it needs a wider gap before it
    # holds a score down.
    matching_title_level_gap_years: float = 3.0
    matching_experience_mismatch_cap: int = 45
    # A posting that never says what it wants cannot be shown as a strong
    # match: its biggest part (required skills, 40) could not be judged at all.
    matching_unknown_requirements_cap: int = 55
    # A posting that names only one or two skills tells us little about what it
    # wants, so matching one of them is not a full skills match.
    matching_min_requirements_for_full: int = 3
    matching_thin_requirements_cap: int = 70
    # Background rescoring
    matching_worker_enabled: bool = True
    # Tailored documents. They are work a signed-in person asked for, so they
    # spend the user AI budget.
    documents_llm_max_input_chars: int = 9000
    documents_llm_max_output_tokens: int = 2500
    documents_per_user_per_day: int = 20
    # Chat. It spends the user AI budget, so it has its own message limit and a
    # hard cap on how many tool steps one question may take.
    chat_max_steps: int = 4
    chat_max_input_chars: int = 6000
    chat_max_output_tokens: int = 700
    chat_messages_per_user_per_day: int = 60
    chat_max_message_chars: int = 1000
    matching_queue_batch: int = 3
    matching_stale_after_seconds: int = 900
    matching_max_attempts: int = 3
    discovery_query_cooldown_days: int = 30
    company_recheck_days: int = 7
    company_recheck_batch: int = 3
    # Website reading
    crawler_user_agent: str = "HiringCopilotBot/0.3 (company and job discovery; respects robots.txt)"
    crawler_max_pages_per_site: int = 6
    crawler_connect_timeout_seconds: float = 5.0
    crawler_read_timeout_seconds: float = 10.0
    crawler_total_timeout_seconds: float = 20.0
    crawler_max_bytes: int = 2_000_000
    crawler_min_delay_seconds: float = 1.0  # between requests to one host
    crawler_max_redirects: int = 5
    company_llm_max_input_chars: int = 8000
    company_llm_max_output_tokens: int = 500
    # Prefix for daily usage counters (tests use their own namespace).
    usage_namespace: str = ""

    @property
    def search_configured(self) -> bool:
        return bool(self.tavily_api_key.strip())

    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key.strip() and self.llm_base_url.strip() and self.llm_model.strip())

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.backend_cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
