import { useEffect, useState } from "react";
import { startRegistration } from "@simplewebauthn/browser";
import {
  Archive,
  Download,
  FileJson,
  KeyRound,
  Lock,
  Music,
  Plus,
  ScrollText,
  Shield,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import { apiFetch } from "../api";
import type { ActivityLogEntry, AuthStatus, BackupSummary, PasskeyItem, UserSummary } from "../types";
import { ModalDialog } from "./ModalDialog";

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${Math.round(kb)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  return `${(mb / 1024).toFixed(1)} GB`;
}

interface AccountLogsViewProps {
  authStatus: AuthStatus;
  onNotify: (msg: string, isError?: boolean) => void;
}

export function AccountLogsView({ authStatus, onNotify }: AccountLogsViewProps) {
  const isAdmin = Boolean(authStatus.user?.is_admin);
  const [passkeys, setPasskeys] = useState<PasskeyItem[]>([]);
  const [pkName, setPkName] = useState("MacBook / Browser Passkey");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [logs, setLogs] = useState<ActivityLogEntry[]>([]);
  const [statusFilter, setStatusFilter] = useState("");

  // Admin user management
  const [users, setUsers] = useState<UserSummary[]>([]);
  const [addOpen, setAddOpen] = useState(false);
  const [newUsername, setNewUsername] = useState("");
  const [newUserPass, setNewUserPass] = useState("");
  const [newUserAdmin, setNewUserAdmin] = useState(false);

  const [resetTarget, setResetTarget] = useState<UserSummary | null>(null);
  const [resetPass, setResetPass] = useState("");

  // Backups
  const [backupSummary, setBackupSummary] = useState<BackupSummary | null>(null);
  const [includeBuiltin, setIncludeBuiltin] = useState(true);
  const [includeSoundfonts, setIncludeSoundfonts] = useState(true);

  async function load() {
    const [pks, lgs, sum, usrs] = await Promise.all([
      apiFetch<PasskeyItem[]>("/api/auth/passkeys"),
      apiFetch<ActivityLogEntry[]>(
        statusFilter ? `/api/logs?limit=150&status_filter=${statusFilter}` : "/api/logs?limit=150"
      ),
      apiFetch<BackupSummary>("/api/backup/summary"),
      isAdmin ? apiFetch<UserSummary[]>("/api/auth/users") : Promise.resolve([]),
    ]);
    setPasskeys(pks);
    setLogs(lgs);
    setBackupSummary(sum);
    if (isAdmin) setUsers(usrs);
  }

  useEffect(() => {
    void load();
  }, [statusFilter, isAdmin]);

  async function enrollPasskey(e: React.FormEvent) {
    e.preventDefault();
    try {
      const optRes = await apiFetch<{
        challenge_id: string;
        name: string;
        options: Parameters<typeof startRegistration>[0]["optionsJSON"];
      }>("/api/auth/passkey/register/options", {
        method: "POST",
        body: JSON.stringify({ name: pkName }),
      });
      const credential = await startRegistration({ optionsJSON: optRes.options });
      await apiFetch("/api/auth/passkey/register/verify", {
        method: "POST",
        body: JSON.stringify({
          challenge_id: optRes.challenge_id,
          name: pkName,
          credential,
        }),
      });
      onNotify("Passkey enrolled successfully");
      await load();
    } catch (err) {
      if (err instanceof Error && (err.name === "NotAllowedError" || err.name === "AbortError")) {
        onNotify("Passkey enrollment was cancelled.", true);
      } else {
        onNotify(err instanceof Error ? err.message : "Failed to enroll passkey", true);
      }
    }
  }

  async function updatePassword(e: React.FormEvent) {
    e.preventDefault();
    try {
      await apiFetch("/api/auth/password", {
        method: "POST",
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      setCurrentPassword("");
      setNewPassword("");
      onNotify("Password updated");
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to change password", true);
    }
  }

  async function handleCreateUser(e: React.FormEvent) {
    e.preventDefault();
    try {
      await apiFetch("/api/auth/users", {
        method: "POST",
        body: JSON.stringify({
          username: newUsername,
          password: newUserPass,
          is_admin: newUserAdmin,
        }),
      });
      setAddOpen(false);
      setNewUsername("");
      setNewUserPass("");
      setNewUserAdmin(false);
      onNotify("User account created");
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to create user", true);
    }
  }

  async function toggleAdmin(u: UserSummary) {
    try {
      await apiFetch(`/api/auth/users/${u.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_admin: !u.is_admin }),
      });
      onNotify(`Updated role for ${u.username}`);
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to update role", true);
    }
  }

  async function handleResetPassword(e: React.FormEvent) {
    e.preventDefault();
    if (!resetTarget) return;
    try {
      await apiFetch(`/api/auth/users/${resetTarget.id}`, {
        method: "PATCH",
        body: JSON.stringify({ password: resetPass }),
      });
      setResetTarget(null);
      setResetPass("");
      onNotify(`Password reset for ${resetTarget.username}`);
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to reset password", true);
    }
  }

  async function handleDeleteUser(u: UserSummary) {
    try {
      await apiFetch(`/api/auth/users/${u.id}`, { method: "DELETE" });
      onNotify(`Removed user ${u.username}`);
      await load();
    } catch (err) {
      onNotify(err instanceof Error ? err.message : "Failed to delete user", true);
    }
  }

  const selectedMusicCount =
    (backupSummary?.music_count ?? 0) +
    (includeBuiltin ? backupSummary?.builtin_count ?? 0 : 0) +
    (includeSoundfonts ? backupSummary?.soundfont_count ?? 0 : 0);
  const selectedMusicBytes =
    (backupSummary?.music_bytes ?? 0) +
    (includeBuiltin ? backupSummary?.builtin_bytes ?? 0 : 0) +
    (includeSoundfonts ? backupSummary?.soundfont_bytes ?? 0 : 0);

  return (
    <div className="space-y-6">
      {/* Backups & Export */}
      <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Archive aria-hidden="true" className="h-5 w-5 text-[#8c6723]" />
            <div>
              <h2 className="font-serif text-xl font-semibold text-[#231d19]">Backups &amp; Export</h2>
              <p className="text-xs text-[#63584e]">
                Download your bell schedules as JSON, your music &amp; bells as a categorized ZIP archive, or a complete tower backup.
              </p>
            </div>
          </div>
        </div>

        <div className="mb-4 flex flex-wrap items-center gap-5 rounded-xl border border-[#e7dfd0] bg-[#f6f1e7]/70 px-3.5 py-2.5 text-xs text-[#3d342c]">
          <label className="inline-flex cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              checked={includeBuiltin}
              onChange={(e) => setIncludeBuiltin(e.target.checked)}
            />
            <span>
              Include built-in tower bells
              {backupSummary ? (
                <span className="ml-1 text-[#63584e]">
                  ({backupSummary.builtin_count} files · {formatBytes(backupSummary.builtin_bytes)})
                </span>
              ) : null}
            </span>
          </label>
          <label className="inline-flex cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              checked={includeSoundfonts}
              onChange={(e) => setIncludeSoundfonts(e.target.checked)}
            />
            <span>
              Include SoundFonts (.sf2)
              {backupSummary ? (
                <span className="ml-1 text-[#63584e]">
                  ({backupSummary.soundfont_count} files · {formatBytes(backupSummary.soundfont_bytes)})
                </span>
              ) : null}
            </span>
          </label>
        </div>

        <div className="grid gap-3 md:grid-cols-3">
          <article className="flex flex-col justify-between rounded-2xl border border-[#e2d8c7] bg-[#f6f1e7]/55 p-4">
            <div>
              <div className="mb-1.5 flex items-center gap-2">
                <FileJson aria-hidden="true" className="h-4 w-4 text-[#7c2330]" />
                <h3 className="font-serif text-lg font-semibold text-[#231d19]">
                  Schedule Only (.json)
                </h3>
              </div>
              <p className="text-xs text-[#63584e]">
                Clock chimes, recurring &amp; seasonal schedules, playlists, liturgical profiles, overrides, mute windows, and settings.
              </p>
              {backupSummary && (
                <p className="mt-2 text-xs font-medium tabular-nums text-[#6f4f16]">
                  {backupSummary.schedule_count} schedule{backupSummary.schedule_count === 1 ? "" : "s"} ·{" "}
                  {backupSummary.playlist_count} playlist{backupSummary.playlist_count === 1 ? "" : "s"}
                </p>
              )}
            </div>
            <div className="mt-4">
              <a
                href="/api/backup/schedule"
                download
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-[#d2c6b2] bg-[#fdfbf6] px-3.5 py-2 text-sm font-medium text-[#231d19] hover:bg-[#efe8da]"
              >
                <Download aria-hidden="true" className="h-4 w-4 text-[#8c6723]" />
                Download Schedule (.json)
              </a>
            </div>
          </article>

          <article className="flex flex-col justify-between rounded-2xl border border-[#e2d8c7] bg-[#f6f1e7]/55 p-4">
            <div>
              <div className="mb-1.5 flex items-center gap-2">
                <Music aria-hidden="true" className="h-4 w-4 text-[#7c2330]" />
                <h3 className="font-serif text-lg font-semibold text-[#231d19]">
                  Music Only (.zip)
                </h3>
              </div>
              <p className="text-xs text-[#63584e]">
                Audio, MIDI hymns, and bells organized into category folders with manifest.json for easy re-import.
              </p>
              {backupSummary && (
                <p className="mt-2 text-xs font-medium tabular-nums text-[#6f4f16]">
                  {selectedMusicCount} file{selectedMusicCount === 1 ? "" : "s"} · {formatBytes(selectedMusicBytes)}
                </p>
              )}
            </div>
            <div className="mt-4">
              <a
                href={`/api/backup/music?include_builtin=${includeBuiltin}&include_soundfonts=${includeSoundfonts}`}
                download
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-[#d2c6b2] bg-[#fdfbf6] px-3.5 py-2 text-sm font-medium text-[#231d19] hover:bg-[#efe8da]"
              >
                <Download aria-hidden="true" className="h-4 w-4 text-[#8c6723]" />
                Download Music (.zip)
              </a>
            </div>
          </article>

          <article className="flex flex-col justify-between rounded-2xl border border-[#d9c7a3] bg-[#f3ead6]/45 p-4">
            <div>
              <div className="mb-1.5 flex items-center gap-2">
                <Archive aria-hidden="true" className="h-4 w-4 text-[#7c2330]" />
                <h3 className="font-serif text-lg font-semibold text-[#231d19]">
                  Schedule + Music (.zip)
                </h3>
              </div>
              <p className="text-xs text-[#63584e]">
                Complete tower backup combining schedule-backup.json and the full categorized music archive.
              </p>
              {backupSummary && (
                <p className="mt-2 text-xs font-medium tabular-nums text-[#6f4f16]">
                  Schedule JSON + {selectedMusicCount} file{selectedMusicCount === 1 ? "" : "s"} ({formatBytes(selectedMusicBytes)})
                </p>
              )}
            </div>
            <div className="mt-4">
              <a
                href={`/api/backup/full?include_builtin=${includeBuiltin}&include_soundfonts=${includeSoundfonts}`}
                download
                className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-[#7c2330] px-3.5 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
              >
                <Download aria-hidden="true" className="h-4 w-4" />
                Download Full Backup (.zip)
              </a>
            </div>
          </article>
        </div>
      </section>

      {/* Parish Users (Admin only) */}
      {isAdmin && (
        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Users className="h-5 w-5 text-[#8c6723]" />
              <div>
                <h2 className="font-serif text-xl font-semibold text-[#231d19]">Parish Users</h2>
                <p className="text-xs text-[#63584e]">
                  Add clergy, vergers, or music staff with their own login and passkeys.
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setAddOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#7c2330] px-3.5 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              <UserPlus className="h-4 w-4" />
              Add User
            </button>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-[#dcd2c0] text-xs uppercase text-[#63584e]">
                  <th className="py-2 pr-4">Username</th>
                  <th className="py-2 pr-4">Role</th>
                  <th className="py-2 pr-4">Passkeys</th>
                  <th className="py-2 pr-4">Created</th>
                  <th className="py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#ebe3d4]">
                {users.map((u) => {
                  const isSelf = u.id === authStatus.user?.id;
                  return (
                    <tr key={u.id}>
                      <td className="py-2.5 pr-4 font-serif text-base font-medium text-[#231d19]">
                        {u.username}{" "}
                        {isSelf && (
                          <span className="ml-1 text-xs font-sans text-[#63584e]">(you)</span>
                        )}
                      </td>
                      <td className="py-2.5 pr-4">
                        <span
                          className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                            u.is_admin
                              ? "border border-[#7c2330]/25 bg-[#f6e8ea] text-[#7c2330]"
                              : "bg-[#efe8da] text-[#3d342c]"
                          }`}
                        >
                          {u.is_admin && <Shield className="h-3 w-3" />}
                          {u.is_admin ? "Admin" : "Member"}
                        </span>
                      </td>
                      <td className="py-2.5 pr-4 text-xs tabular-nums text-[#63584e]">
                        {u.passkey_count}
                      </td>
                      <td className="py-2.5 pr-4 text-xs tabular-nums text-[#63584e]">
                        {new Date(u.created_at).toLocaleDateString()}
                      </td>
                      <td className="py-2.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => void toggleAdmin(u)}
                            className="rounded-lg border border-[#d2c6b2] bg-[#f6f1e7] px-2.5 py-1 text-xs font-medium text-[#231d19] hover:bg-[#efe8da]"
                          >
                            {u.is_admin ? "Demote" : "Make Admin"}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setResetTarget(u);
                              setResetPass("");
                            }}
                            className="rounded-lg border border-[#d2c6b2] bg-[#f6f1e7] px-2.5 py-1 text-xs font-medium text-[#231d19] hover:bg-[#efe8da]"
                          >
                            Reset Password
                          </button>
                          <button
                            type="button"
                            disabled={isSelf}
                            onClick={() => void handleDeleteUser(u)}
                            aria-label={`Delete ${u.username}`}
                            title={isSelf ? "Cannot delete your own account" : `Delete ${u.username}`}
                            className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#faeaea] hover:text-[#9b2226] disabled:cursor-not-allowed disabled:opacity-30"
                          >
                            <Trash2 className="h-4 w-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {/* Passkeys */}
        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <div className="mb-4 flex items-center gap-2">
            <KeyRound className="h-5 w-5 text-[#8c6723]" />
            <div>
              <h2 className="font-serif text-xl font-semibold text-[#231d19]">Passkeys (WebAuthn)</h2>
              <p className="text-xs text-[#63584e]">
                Sign in with Touch ID, Face ID, or a hardware security key.
              </p>
            </div>
          </div>

          {!authStatus.webauthn_secure_context && (
            <div className="mb-4 rounded-xl border border-[#d9c7a3] bg-[#f3ead6] p-3 text-xs text-[#6f4f16]">
              WebAuthn requires <code>localhost</code> or HTTPS. On a LAN/Tailscale IP over HTTP, browsers block passkey
              registration—use HTTPS via a reverse proxy (e.g., Caddy) on your server if you want passkeys
              across devices.
            </div>
          )}

          <form onSubmit={enrollPasskey} className="mb-4 flex gap-2">
            <input
              aria-label="Passkey label"
              required
              value={pkName}
              onChange={(e) => setPkName(e.target.value)}
              className="flex-1 rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
            <button
              type="submit"
              disabled={!authStatus.webauthn_secure_context}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#7c2330] px-3.5 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24] disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              Add Passkey
            </button>
          </form>

          {passkeys.length === 0 ? (
            <p className="text-sm text-[#63584e]">No passkeys registered yet.</p>
          ) : (
            <div className="divide-y divide-[#ebe3d4] text-sm">
              {passkeys.map((pk) => (
                <div key={pk.id} className="flex items-center justify-between py-2.5">
                  <div>
                    <p className="font-serif text-base font-medium text-[#231d19]">{pk.name}</p>
                    <p className="text-xs text-[#63584e]">
                      Added {new Date(pk.created_at).toLocaleDateString()}
                      {pk.last_used_at
                        ? ` · Last used ${new Date(pk.last_used_at).toLocaleString()}`
                        : ""}
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      await apiFetch(`/api/auth/passkeys/${pk.id}`, { method: "DELETE" });
                      await load();
                    }}
                    aria-label={`Remove ${pk.name}`}
                    className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#faeaea] hover:text-[#9b2226]"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Change Password */}
        <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
          <div className="mb-4 flex items-center gap-2">
            <Lock className="h-5 w-5 text-[#8c6723]" />
            <div>
              <h2 className="font-serif text-xl font-semibold text-[#231d19]">Change Password</h2>
              <p className="text-xs text-[#63584e]">
                Signed in as <strong>{authStatus.user?.username}</strong>
              </p>
            </div>
          </div>

          <form onSubmit={updatePassword} className="space-y-3">
            <div>
              <label htmlFor="pw-cur" className="mb-1 block text-xs font-medium text-[#3d342c]">
                Current Password
              </label>
              <input
                id="pw-cur"
                type="password"
                required
                autoComplete="current-password"
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="pw-new" className="mb-1 block text-xs font-medium text-[#3d342c]">
                New Password (6+ characters)
              </label>
              <input
                id="pw-new"
                type="password"
                required
                minLength={6}
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
              />
            </div>
            <button
              type="submit"
              className="rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              Update Password
            </button>
          </form>
        </section>
      </div>

      {/* Activity Log */}
      <section className="rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-5 shadow-xs">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <ScrollText className="h-5 w-5 text-[#8c6723]" />
            <h2 className="font-serif text-xl font-semibold text-[#231d19]">Full Activity Log</h2>
          </div>
          <select
            aria-label="Filter log status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-xl border border-[#d2c6b2] bg-white px-3 py-1.5 text-sm"
          >
            <option value="">All Statuses</option>
            <option value="played">Played</option>
            <option value="skipped">Skipped</option>
            <option value="stopped">Stopped</option>
            <option value="error">Errors</option>
          </select>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-[#dcd2c0] text-xs uppercase text-[#63584e]">
                <th className="py-2 pr-4">Time</th>
                <th className="py-2 pr-4">Title</th>
                <th className="py-2 pr-4">Source</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2">Detail</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#ebe3d4]">
              {logs.map((l, idx) => (
                <tr key={l.id ?? idx}>
                  <td className="py-2 pr-4 text-xs tabular-nums text-[#63584e]">
                    {new Date(l.timestamp).toLocaleString()}
                  </td>
                  <td className="py-2 pr-4 font-serif text-base font-medium text-[#231d19]">
                    {l.title}
                  </td>
                  <td className="py-2 pr-4 text-xs text-[#63584e]">{l.source}</td>
                  <td className="py-2 pr-4 text-xs font-medium">{l.status}</td>
                  <td className="py-2 text-xs text-[#63584e]">{l.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Add User Modal */}
      <ModalDialog open={addOpen} title="Add Parish User" onClose={() => setAddOpen(false)}>
        <form onSubmit={handleCreateUser} className="space-y-4">
          <div>
            <label htmlFor="nu-name" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Username
            </label>
            <input
              id="nu-name"
              required
              autoFocus
              minLength={2}
              spellCheck={false}
              autoCapitalize="none"
              autoCorrect="off"
              value={newUsername}
              onChange={(e) => setNewUsername(e.target.value)}
              placeholder="organist"
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label htmlFor="nu-pass" className="mb-1 block text-xs font-medium text-[#3d342c]">
              Initial Password (6+ characters)
            </label>
            <input
              id="nu-pass"
              type="password"
              required
              minLength={6}
              autoComplete="new-password"
              value={newUserPass}
              onChange={(e) => setNewUserPass(e.target.value)}
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
          </div>
          <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-[#231d19]">
            <input
              type="checkbox"
              checked={newUserAdmin}
              onChange={(e) => setNewUserAdmin(e.target.checked)}
            />
            Grant Administrator privileges (can manage users)
          </label>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setAddOpen(false)}
              className="rounded-xl border border-[#d2c6b2] px-4 py-2 text-sm text-[#63584e] hover:bg-[#efe8da]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              Create User
            </button>
          </div>
        </form>
      </ModalDialog>

      {/* Reset Password Modal */}
      <ModalDialog
        open={Boolean(resetTarget)}
        title={`Reset Password — ${resetTarget?.username ?? ""}`}
        onClose={() => setResetTarget(null)}
      >
        <form onSubmit={handleResetPassword} className="space-y-4">
          <div>
            <label htmlFor="rp-pass" className="mb-1 block text-xs font-medium text-[#3d342c]">
              New Password (6+ characters)
            </label>
            <input
              id="rp-pass"
              type="password"
              required
              autoFocus
              minLength={6}
              autoComplete="new-password"
              value={resetPass}
              onChange={(e) => setResetPass(e.target.value)}
              className="w-full rounded-xl border border-[#d2c6b2] bg-white px-3 py-2 text-sm"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setResetTarget(null)}
              className="rounded-xl border border-[#d2c6b2] px-4 py-2 text-sm text-[#63584e] hover:bg-[#efe8da]"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-[#7c2330] px-4 py-2 text-sm font-semibold text-[#fdfbf6] hover:bg-[#621a24]"
            >
              Set New Password
            </button>
          </div>
        </form>
      </ModalDialog>
    </div>
  );
}
