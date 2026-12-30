import * as RadixDialog from "@radix-ui/react-dialog";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { AlertTriangle, ChevronLeft, ChevronRight, Inbox, Loader2, X } from "lucide-react";
import { useId, type ComponentProps, type ReactNode, type Ref } from "react";
import { cn, formatNumber } from "@/lib/format";

const button = cva(
  "inline-flex items-center justify-center gap-2 rounded-md font-medium whitespace-nowrap transition-colors disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        primary: "bg-brand text-brand-ink hover:opacity-90",
        outline: "border border-line bg-surface hover:bg-muted",
        ghost: "hover:bg-muted",
        danger: "border border-danger text-danger hover:bg-danger-soft",
      },
      size: { md: "h-9 px-3.5", sm: "h-8 px-2.5 text-xs", icon: "size-9" },
    },
    defaultVariants: { variant: "primary", size: "md" },
  },
);
export function Button({
  className, variant, size, asChild, busy, children, disabled, ...props
}: ComponentProps<"button"> & VariantProps<typeof button> & { asChild?: boolean; busy?: boolean }) {
  if (asChild) return <Slot className={cn(button({ variant, size }), className)} {...props}>{children}</Slot>;
  return (
    <button type="button" className={cn(button({ variant, size }), className)} disabled={disabled || busy} {...props}>
      {busy && <Loader2 className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

const control = "h-9 w-full rounded-md border border-line bg-surface px-2.5 text-sm aria-invalid:border-danger disabled:opacity-60";
export const Input = ({ className, ...props }: ComponentProps<"input">) => <input className={cn(control, className)} {...props} />;
export const Select = ({ className, ...props }: ComponentProps<"select">) => <select className={cn(control, className)} {...props} />;

export function Field({ label, error, hint, children }: {
  label: string; error?: string; hint?: string; children: (props: { id: string; "aria-invalid"?: boolean; "aria-describedby"?: string }) => ReactNode;
}) {
  const id = useId();
  const note = error ?? hint;
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-xs font-medium text-ink-2">{label}</label>
      {children({ id, "aria-invalid": error ? true : undefined, "aria-describedby": note ? `${id}-note` : undefined })}
      {note && <p id={`${id}-note`} className={cn("text-xs", error ? "text-danger" : "text-ink-2")}>{note}</p>}
    </div>
  );
}

export function Card({ title, action, className, children }: { title?: ReactNode; action?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <section className={cn("min-w-0 rounded-lg border border-line bg-surface p-4", className)}>
      {(title || action) && (
        <header className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">{title}</h2>
          {action}
        </header>
      )}
      {children}
    </section>
  );
}

export function PageHeader({ title, description, children }: { title: string; description?: ReactNode; children?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-xl font-semibold">{title}</h1>
        {description && <p className="mt-0.5 text-ink-2">{description}</p>}
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </div>
  );
}

const tones = {
  neutral: "bg-muted text-ink-2", brand: "bg-brand-soft text-brand", ok: "bg-ok-soft text-ok", warn: "bg-warn-soft text-warn", danger: "bg-danger-soft text-danger",
};
export type Tone = keyof typeof tones;
export const Badge = ({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) => (
  <span className={cn("inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap", tones[tone])}>{children}</span>
);

export function Alert({ tone = "danger", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <div role={tone === "danger" ? "alert" : "status"} className={cn("flex items-start gap-2 rounded-md px-3 py-2", tones[tone])}>
      {(tone === "danger" || tone === "warn") && <AlertTriangle className="mt-0.5 size-4 shrink-0" aria-hidden />}
      <div className="min-w-0">{children}</div>
    </div>
  );
}

export const Loading = ({ label = "Loading…" }: { label?: string }) => (
  <div role="status" className="flex items-center justify-center gap-2 py-12 text-ink-2"><Loader2 className="size-4 animate-spin" aria-hidden />{label}</div>
);
export const Empty = ({ children }: { children: ReactNode }) => (
  <div className="flex flex-col items-center gap-2 py-10 text-center text-ink-2"><Inbox className="size-6" aria-hidden />{children}</div>
);
export function Failed({ error, retry }: { error: Error; retry?: () => void }) {
  return (
    <Alert>
      <p>{error.message}</p>
      {retry && <button type="button" className="mt-1 font-medium underline" onClick={retry}>Try again</button>}
    </Alert>
  );
}

export function Dialog({ open, onClose, title, description, children }: { open: boolean; onClose: () => void; title: string; description?: string; children: ReactNode }) {
  return (
    <RadixDialog.Root open={open} onOpenChange={(value) => !value && onClose()}>
      <RadixDialog.Portal>
        <RadixDialog.Overlay className="fixed inset-0 z-40 bg-black/50" />
        <RadixDialog.Content
          className="fixed top-1/2 left-1/2 z-50 max-h-[90dvh] w-[min(34rem,calc(100vw-2rem))] -translate-1/2 overflow-y-auto rounded-lg border border-line bg-surface p-5 shadow-xl"
          {...(description ? {} : { "aria-describedby": undefined })}
        >
          <RadixDialog.Title className="pr-8 text-base font-semibold">{title}</RadixDialog.Title>
          {description && <RadixDialog.Description className="mt-1 text-ink-2">{description}</RadixDialog.Description>}
          <div className="mt-4">{children}</div>
          <RadixDialog.Close className="absolute top-4 right-4 rounded p-1 hover:bg-muted" aria-label="Close"><X className="size-4" /></RadixDialog.Close>
        </RadixDialog.Content>
      </RadixDialog.Portal>
    </RadixDialog.Root>
  );
}

export const Table = ({ label, children, className, scrollRef, rowCount }: { label: string; children: ReactNode; className?: string; scrollRef?: Ref<HTMLDivElement>; rowCount?: number }) => (
  <div ref={scrollRef} className={cn("relative overflow-x-auto", className)} tabIndex={0} role="region" aria-label={label}>
    <table aria-rowcount={rowCount} className="w-full border-collapse text-left [&_td]:border-t [&_td]:border-line [&_td]:px-3 [&_td]:py-2 [&_th]:px-3 [&_th]:py-2 [&_th]:text-xs [&_th]:font-semibold [&_th]:whitespace-nowrap [&_th]:text-ink-2">
      {children}
    </table>
  </div>
);

export function Pager({ page, pageSize, total, onPage }: { page: number; pageSize: number; total: number; onPage: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const from = total ? (page - 1) * pageSize + 1 : 0;
  return (
    <nav aria-label="Pages" className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-ink-2">
      <span>{formatNumber(from)}–{formatNumber(Math.min(page * pageSize, total))} of {formatNumber(total)}</span>
      <span className="flex items-center gap-2">
        <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft />Previous</Button>
        <span>Page {formatNumber(page)} of {formatNumber(pages)}</span>
        <Button variant="outline" size="sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next<ChevronRight /></Button>
      </span>
    </nav>
  );
}
