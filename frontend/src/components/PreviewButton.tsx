import { Headphones, Square } from "lucide-react";

interface PreviewButtonProps {
  active?: boolean;
  disabled?: boolean;
  compact?: boolean;
  label?: string;
  onClick: () => void;
}

export function PreviewButton({
  active = false,
  disabled = false,
  compact = false,
  label = "Preview",
  onClick,
}: PreviewButtonProps) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      title={active ? "Stop browser preview" : "Listen in browser (local only)"}
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-xl border text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${
        compact ? "px-2.5 py-2" : "px-3 py-1.5"
      } ${
        active
          ? "border-[#2a4d69]/40 bg-[#e7eff5] text-[#1f3b52] hover:bg-[#dae6f0]"
          : "border-[#dcd2c0] bg-[#fdfbf6] text-[#231d19] hover:border-[#2a4d69]/40 hover:bg-[#efe8da]"
      }`}
    >
      {active ? (
        <>
          <Square className="h-3.5 w-3.5 fill-current" />
          {!compact && "Stop"}
        </>
      ) : (
        <>
          <Headphones className="h-3.5 w-3.5 text-[#2a4d69]" />
          {!compact && label}
        </>
      )}
    </button>
  );
}
