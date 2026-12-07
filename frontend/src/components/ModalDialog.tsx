import { useEffect, useId, useRef, type ReactNode } from "react";
import { X } from "lucide-react";

interface ModalDialogProps {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
  maxWidthClass?: string;
}

export function ModalDialog({
  open,
  title,
  onClose,
  children,
  maxWidthClass = "max-w-lg",
}: ModalDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dlg = dialogRef.current;
    if (!dlg) return;
    if (open && !dlg.open) {
      dlg.showModal();
    } else if (!open && dlg.open) {
      dlg.close();
    }
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={() => {
        if (dialogRef.current) {
          dialogRef.current.returnValue = "";
        }
        onClose();
      }}
      className={`m-auto open:flex max-h-[90dvh] w-[calc(100%-1rem)] sm:w-[calc(100%-2rem)] flex-col overflow-hidden ${maxWidthClass} rounded-2xl border border-[#dcd2c0] bg-[#fdfbf6] p-0 text-[#231d19] shadow-2xl`}
    >
      <div className="flex shrink-0 items-center justify-between border-b border-[#e7dfd0] bg-[#f6f1e7]/70 px-4 py-3 sm:px-5 sm:py-4">
        <h1 id={titleId} className="font-serif text-lg sm:text-xl font-semibold text-[#7c2330]">
          {title}
        </h1>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close dialog"
          className="rounded-lg p-1.5 text-[#63584e] hover:bg-[#efe8da] hover:text-[#231d19]"
        >
          <X className="h-5 w-5" />
        </button>
      </div>
      <div className="overflow-y-auto p-4 sm:p-5">{children}</div>
    </dialog>
  );
}
