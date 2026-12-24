import { useAuth } from "../lib/AuthContext";

export function Login() {
  const { signInWithGoogle } = useAuth();

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-sm rounded-xl border border-slate-200 bg-white p-8 text-center shadow-sm">
        <h1 className="text-xl font-semibold text-slate-900">Hiring Copilot</h1>
        <p className="mt-2 text-sm text-slate-500">
          Find jobs, match your resume, and track your applications in one place.
        </p>
        <button
          onClick={() => void signInWithGoogle()}
          className="mt-6 w-full rounded-md bg-slate-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-slate-800"
        >
          Continue with Google
        </button>
      </div>
    </div>
  );
}
