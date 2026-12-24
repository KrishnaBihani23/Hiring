"""Supabase client using the service role key.

This key bypasses Row Level Security, so every query built with it MUST
also filter by the authenticated user's id in application code. Never
return rows to a user without that filter.
"""

from functools import lru_cache

from supabase import Client, create_client

from app.core.config import get_settings


@lru_cache
def get_service_client() -> Client:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set to use the Supabase client"
        )
    return create_client(settings.supabase_url, settings.supabase_service_role_key)
