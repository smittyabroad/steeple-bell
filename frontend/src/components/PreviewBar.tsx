import { useEffect, useRef, useState } from "react";
import { Headphones, Loader2, SkipBack, SkipForward, X } from "lucide-react";
import type { PreviewSession } from "../types";

interface PreviewBarProps {
  session: PreviewSession;
  onClose: () => void;
}

export function PreviewBar({ session, onClose }: PreviewBarProps) {
  const [index, setIndex] = useState(0);
  const [loading, setLoading] = useState(true);
  const [waitingGap, setWaitingGap] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");
  const audioRef = useRef<HTMLAudioElement>(null);
  const gapTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setIndex(0);
    setErrorMsg("");
    setWaitingGap(false);
    if (gapTimerRef.current !== null) {
      window.clearTimeout(gapTimerRef.current);
      gapTimerRef.current = null;
    }
  }, [session]);

  useEffect(() => {
    return () => {
      if (gapTimerRef.current !== null) {
        window.clearTimeout(gapTimerRef.current);
      }
    };
  }, []);

  const current = session.items[index];
  if (!current) return null;

  const isPlaylist = session.items.length > 1;
  const src = `/api/library/${current.mediaId}/preview`;

  function handleEnded() {
    if (index + 1 >= session.items.length) return;
    const delayMs = Math.max(0, Math.round(current.gapSec * 1000));
    if (delayMs > 0) {
      setWaitingGap(true);
      gapTimerRef.current = window.setTimeout(() => {
        setWaitingGap(false);
        setIndex((i) => i + 1);
      }, delayMs);
    } else {
      setIndex((i) => i + 1);
    }
  }

  return (
    <aside
      aria-label="Browser audio preview player"
      className="fixed inset-x-0 bottom-0 z-40 border-t border-[#cbbda7] bg-[#fdfbf6]/95 pb-[max(0.75rem,env(safe-area-inset-bottom))] pl-[env(safe-area-inset-left)] pr-[env(safe-area-inset-right)] shadow-2xl backdrop-blur-md"
    >
      <div className="mx-auto flex max-w-7xl flex-col gap-2.5 px-3 pt-2.5 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between sm:gap-3 sm:px-4 sm:pt-3">
        <div className="flex min-w-0 items-center gap-3">
          <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#e7eff5] text-[#2a4d69] ring-1 ring-[#2a4d69]/25">
            {loading ? <Loader2 className="h-5 w-5 animate-spin" /> : <Headphones className="h-5 w-5" />}
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-[#e7eff5] px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-[#2a4d69]">
                Browser Preview · Local Only (Not Ringing Tower)
              </span>
              <span className="rounded bg-[#efe8da] px-1.5 py-0.5 text-[10px] font-semibold uppercase text-[#63584e]">
                {current.kind}
              </span>
              {isPlaylist && (
                <span className="text-xs text-[#63584e]">
                  Track {index + 1} of {session.items.length}
                </span>
              )}
            </div>
            <p className="mt-0.5 truncate font-serif text-base font-medium text-[#231d19]">
              {isPlaylist ? `${session.title} — ${current.name}` : current.name}
            </p>
            {waitingGap && (
              <p className="text-xs text-[#8c6723]">Pausing {current.gapSec}s before next track...</p>
            )}
            {errorMsg && <p className="text-xs text-[#9b2226]">{errorMsg}</p>}
          </div>
        </div>

        <div className="flex w-full flex-wrap items-center justify-between gap-2 sm:w-auto sm:flex-initial sm:justify-end">
          {isPlaylist && (
            <div className="flex items-center gap-1">
              <button
                type="button"
                disabled={index === 0}
                onClick={() => setIndex((i) => Math.max(0, i - 1))}
                aria-label="Previous preview track"
                className="rounded-lg border border-[#dcd2c0] p-1.5 text-[#63584e] hover:bg-[#efe8da] disabled:opacity-40"
              >
                <SkipBack className="h-4 w-4" />
              </button>
              <button
                type="button"
                disabled={index >= session.items.length - 1}
                onClick={() => setIndex((i) => Math.min(session.items.length - 1, i + 1))}
                aria-label="Next preview track"
                className="rounded-lg border border-[#dcd2c0] p-1.5 text-[#63584e] hover:bg-[#efe8da] disabled:opacity-40"
              >
                <SkipForward className="h-4 w-4" />
              </button>
            </div>
          )}

          <audio
            ref={audioRef}
            key={`${session.key}-${index}-${current.mediaId}`}
            src={src}
            controls
            autoPlay
            onLoadStart={() => {
              setLoading(true);
              setErrorMsg("");
            }}
            onCanPlay={() => setLoading(false)}
            onError={() => {
              setLoading(false);
              setErrorMsg("Could not load audio preview in browser.");
            }}
            onEnded={handleEnded}
            className="h-10 min-w-0 flex-1 sm:h-9 sm:w-72 sm:flex-initial"
          />

          <button
            type="button"
            onClick={onClose}
            aria-label="Close audio preview"
            className="rounded-lg border border-[#dcd2c0] p-2 text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>
    </aside>
  );
}
