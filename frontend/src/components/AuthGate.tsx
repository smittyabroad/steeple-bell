import { useState } from "react";
import { startAuthentication } from "@simplewebauthn/browser";
import { Eye, EyeOff, KeyRound, ShieldCheck } from "lucide-react";
import { apiFetch } from "../api";
import type { AuthStatus, AuthUser } from "../types";
import { TowerCrest } from "./TowerCrest";

interface AuthGateProps {
  authStatus: AuthStatus;
  onAuthenticated: (user: AuthUser) => void;
}

export function AuthGate({ authStatus, onAuthenticated }: AuthGateProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const isSetup = authStatus.needs_setup;

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const endpoint = isSetup ? "/api/auth/setup" : "/api/auth/login";
      const res = await apiFetch<{ user: AuthUser }>(endpoint, {
        method: "POST",
        body: JSON.stringify({ username, password }),
      });
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  }

  async function handlePasskeySignIn() {
    setError("");
    setBusy(true);
    try {
      const optRes = await apiFetch<{
        challenge_id: string;
        options: Parameters<typeof startAuthentication>[0]["optionsJSON"];
      }>("/api/auth/passkey/login/options", {
        method: "POST",
        body: JSON.stringify({ username: username.trim() || null }),
      });
      const credential = await startAuthentication({ optionsJSON: optRes.options });
      const verifyRes = await apiFetch<{ user: AuthUser }>("/api/auth/passkey/login/verify", {
        method: "POST",
        body: JSON.stringify({
          challenge_id: optRes.challenge_id,
          credential,
        }),
      });
      onAuthenticated(verifyRes.user);
    } catch (err) {
      if (err instanceof Error && (err.name === "NotAllowedError" || err.name === "AbortError")) {
        setError("Passkey prompt was cancelled.");
      } else {
        setError(err instanceof Error ? err.message : "Passkey sign-in failed");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-[#f6f1e7] px-4 py-12">
      <div className="w-full max-w-md rounded-2xl border border-[#dfd6c6] bg-[#fdfbf6] p-8 shadow-xl">
        <div className="mb-6 flex items-center gap-3.5">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-[#f6e8ea] text-[#7c2330] ring-1 ring-[#7c2330]/25">
            <TowerCrest className="h-7 w-7" />
          </div>
          <div>
            <h1 className="font-serif text-2xl font-semibold text-[#231d19]">
              {isSetup ? "Configure Steeple Bell" : "Steeple Bell"}
            </h1>
            <p className="text-sm text-[#63584e]">
              {isSetup
                ? "Set up your administrator account for this bell tower."
                : "Parish Carillon & Liturgical Bell Controller"}
            </p>
          </div>
        </div>

        {error && (
          <div
            role="alert"
            className="mb-4 rounded-xl border border-[#9b2226]/30 bg-[#faeaea] px-4 py-2.5 text-sm text-[#7a1a1d]"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="auth-username" className="mb-1.5 block text-sm font-medium text-[#3d342c]">
              Username
            </label>
            <input
              id="auth-username"
              name="username"
              type="text"
              required
              autoFocus
              spellCheck={false}
              autoCapitalize="none"
              autoCorrect="off"
              autoComplete={isSetup ? "username" : "username webauthn"}
              enterKeyHint="next"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="admin"
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3.5 py-2.5 text-[#231d19] placeholder:text-[#9c8f7e] focus:border-[#7c2330] focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="auth-password" className="mb-1.5 block text-sm font-medium text-[#3d342c]">
              Password
            </label>
            <div className="relative">
              <input
                id="auth-password"
                name="password"
                type={showPassword ? "text" : "password"}
                required
                minLength={isSetup ? 6 : 1}
                autoComplete={isSetup ? "new-password" : "current-password"}
                enterKeyHint="done"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={isSetup ? "At least 6 characters" : "Enter password"}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white py-2.5 pl-3.5 pr-11 text-[#231d19] placeholder:text-[#9c8f7e] focus:border-[#7c2330] focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? "Hide password" : "Show password"}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
              >
                {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>

          <button
            type="submit"
            disabled={busy}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#7c2330] px-4 py-2.5 font-semibold text-[#fdfbf6] transition hover:bg-[#621a24] disabled:opacity-50"
          >
            <ShieldCheck className="h-4 w-4" />
            {isSetup ? "Create Admin Account" : "Sign In"}
          </button>
        </form>

        {!isSetup && (
          <div className="mt-5 border-t border-[#e7dfd0] pt-5">
            <button
              type="button"
              disabled={busy || !authStatus.webauthn_secure_context}
              onClick={handlePasskeySignIn}
              className="flex w-full items-center justify-center gap-2 rounded-xl border border-[#d2c6b2] bg-[#efe8da]/60 px-4 py-2.5 text-sm font-medium text-[#231d19] transition hover:bg-[#efe8da] disabled:cursor-not-allowed disabled:opacity-50"
            >
              <KeyRound className="h-4 w-4 text-[#8c6723]" />
              Sign in with Passkey
            </button>
            {!authStatus.webauthn_secure_context && (
              <p className="mt-2 text-xs text-[#63584e]">
                Passkeys require HTTPS on LAN hostnames (or <code>localhost</code>). Use username &amp; password over
                plain HTTP, or place Caddy/nginx HTTPS in front of Steeple Bell.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
