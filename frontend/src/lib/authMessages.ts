import type { AuthError } from "@supabase/supabase-js";

export const GOOGLE_LOGIN_ENABLED = import.meta.env.VITE_ENABLE_GOOGLE_LOGIN === "true";

/** One message for every credential problem, so the login form never reveals
 * whether an email address has an account (wrong password, unknown email and
 * unconfirmed email all look the same). */
export const INVALID_CREDENTIALS_MESSAGE = "Email or password is incorrect.";

export function loginErrorMessage(error: Pick<AuthError, "status"> | null | undefined): string {
  if (error?.status === 429) {
    return "Too many sign-in attempts. Please wait a few minutes and try again.";
  }
  if (error?.status !== undefined && error.status >= 500) {
    return "The sign-in service is having trouble. Please try again shortly.";
  }
  if (error?.status === 0 || error?.status === undefined) {
    return "Could not reach the sign-in service. Check your connection and try again.";
  }
  return INVALID_CREDENTIALS_MESSAGE;
}
