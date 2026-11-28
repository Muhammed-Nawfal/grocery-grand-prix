import { useState, type FormEvent } from "react";
import { FlagLogo, type User } from "./Header";

interface Props {
  mode: "login" | "register";
  onSwitch: (mode: "login" | "register") => void;
  onDone: (user: User) => void;
}

const field =
  "w-full rounded-lg border border-edge bg-asphalt px-3 py-2.5 text-sm outline-none placeholder:text-muted/60 focus:border-f1";
const label = "mb-1.5 block text-[10px] font-bold uppercase tracking-[0.2em] text-muted";

/**
 * Log in / Create account. UI only for now: the backend has no accounts yet, so this just
 * remembers a display name in this browser (localStorage, see App.tsx). No password leaves the page.
 */
export function Auth({ mode, onSwitch, onDone }: Props) {
  const register = mode === "register";
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [agreed, setAgreed] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!/^\S+@\S+\.\S+$/.test(email)) return setError("Enter a valid email address.");
    if (password.length < 8) return setError("Password needs at least 8 characters.");
    if (register && !name.trim()) return setError("Pick a display name.");
    if (register && !agreed) return setError("Please accept the terms to continue.");
    setError(null);
    onDone({ name: register ? name.trim() : email.split("@")[0], email });
  };

  return (
    <section aria-label={register ? "Create account" : "Log in"} className="mx-auto w-full max-w-sm pt-10">
      <form onSubmit={submit} noValidate className="overflow-hidden rounded-2xl border border-edge border-t-f1 border-t-2 bg-pit shadow-2xl shadow-black/50">
        <div className="space-y-4 p-6">
          <div className="flex items-start justify-between gap-3">
            <div>
              <p className="text-[10px] font-bold uppercase tracking-[0.25em] text-f1">{register ? "New driver entry" : "Driver sign in"}</p>
              <h1 className="display mt-1 text-2xl">{register ? "Join the grid" : "Welcome back"}</h1>
              <p className="mt-1 text-sm text-muted">
                {register ? "Create an account to keep your regular shops ready." : "Access your lists and get back on track."}
              </p>
            </div>
            <FlagLogo size={36} />
          </div>

          {register && (
            <div>
              <label htmlFor="auth-name" className={label}>Display name</label>
              <input id="auth-name" className={field} placeholder="Jamie Davies" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
            </div>
          )}
          <div>
            <label htmlFor="auth-email" className={label}>Email address</label>
            <input id="auth-email" type="email" className={field} placeholder="jamie@example.com" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div>
            <div className="flex items-center justify-between">
              <label htmlFor="auth-password" className={label}>Password</label>
              {!register && (
                <button type="button" className="mb-1.5 text-[11px] font-semibold text-muted hover:text-white" onClick={() => setError("Password reset isn't available in this prototype.")}>
                  Forgot password?
                </button>
              )}
            </div>
            <input id="auth-password" type="password" className={field} placeholder="••••••••" autoComplete={register ? "new-password" : "current-password"} value={password} onChange={(e) => setPassword(e.target.value)} />
          </div>

          {register && (
            <label className="flex items-start gap-2 text-xs text-muted">
              <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} className="mt-0.5 accent-red-600" />
              I agree to the terms and understand this is a UI prototype.
            </label>
          )}

          {error && <p role="alert" className="rounded-lg border border-f1/40 bg-f1/10 px-3 py-2 text-sm text-red-200">{error}</p>}

          <button type="submit" className="display w-full rounded-lg bg-f1 py-3 text-sm shadow-lg shadow-f1/30 transition hover:brightness-110">
            {register ? "Create my account" : "Enter the paddock"} →
          </button>

          <div className="flex items-center gap-3 text-[10px] uppercase tracking-[0.2em] text-muted" aria-hidden="true">
            <span className="h-px flex-1 bg-edge" /> or continue with <span className="h-px flex-1 bg-edge" />
          </div>
          <button
            type="button"
            onClick={() => setError("Google sign-in isn't available in this prototype.")}
            className="w-full rounded-lg border border-edge bg-pit-2 py-2.5 text-sm font-semibold hover:border-muted"
          >
            Continue with Google
          </button>

          <p className="text-center text-xs text-muted">
            {register ? "Already have an account? " : "New to the grid? "}
            <button type="button" onClick={() => onSwitch(register ? "login" : "register")} className="font-semibold text-white underline decoration-f1 underline-offset-4">
              {register ? "Log in" : "Create account"}
            </button>
          </p>
        </div>
        <p className="border-t border-edge bg-black/30 px-6 py-3 text-center text-[10px] uppercase tracking-[0.2em] text-muted">
          Prototype mode · nothing is sent to a server
        </p>
      </form>
    </section>
  );
}
