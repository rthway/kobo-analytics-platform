import * as Popover from "@radix-ui/react-popover";
import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { addDays, BS_MONTHS, BS_MONTHS_NEPALI, BS_YEARS, daysInMonth, formatBs, nepalDay, toBs, toIso } from "@/lib/bs";
import { cn, formatDate } from "@/lib/format";
import { Button, Select } from "./ui";

const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const STEPS: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
const weekday = (date: string) => new Date(`${date}T00:00:00Z`).getUTCDay();

interface Props {
  id?: string; value?: string; min?: string; max?: string;
  /** Gregorian ISO date, or "" when cleared */
  onChange: (date: string) => void;
}

/** Picks a day from the Nepali calendar, with the Gregorian day under each number. */
export function DatePicker({ id, value, min, max, onChange }: Props) {
  const today = nepalDay();
  const [open, setOpen] = useState(false);
  const [focused, setFocused] = useState(value || today);
  const grid = useRef<HTMLDivElement>(null);
  const moveFocus = useRef(false);
  const shown = toBs(focused) ?? toBs(today)!;
  const first = toIso({ ...shown, day: 1 });
  const count = daysInMonth(shown.year, shown.month);
  const blocked = (date: string) => Boolean((min && date < min) || (max && date > max));

  useEffect(() => {
    if (!moveFocus.current) return;
    moveFocus.current = false;
    grid.current?.querySelector<HTMLElement>(`[data-date="${focused}"]`)?.focus();
  }, [focused]);

  const show = (year: number, month: number) => {
    if (month < 1) [year, month] = [year - 1, 12];
    if (month > 12) [year, month] = [year + 1, 1];
    if (BS_YEARS.includes(year)) setFocused(toIso({ year, month, day: Math.min(shown.day, daysInMonth(year, month)) }));
  };
  const pick = (date: string) => {
    onChange(date);
    setOpen(false);
  };
  const onKeyDown = (e: KeyboardEvent) => {
    const step = STEPS[e.key];
    if (!step) return;
    e.preventDefault();
    const next = addDays(focused, step);
    if (!toBs(next)) return;
    moveFocus.current = true;
    setFocused(next);
  };

  return (
    <Popover.Root open={open} onOpenChange={(next) => { if (next) setFocused(value || today); setOpen(next); }}>
      <Popover.Trigger asChild>
        <button type="button" id={id} aria-describedby={id && `${id}-value`} className="flex h-9 w-full items-center justify-between gap-2 rounded-md border border-line bg-surface px-2.5 text-left text-sm">
          <span id={id && `${id}-value`} className={cn("truncate", !value && "text-ink-2")}>{value ? formatBs(value).replace(" BS", "") || formatDate(value) : "Any date"}</span>
          <CalendarDays className="size-4 shrink-0 text-ink-2" aria-hidden />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="start" sideOffset={6} collisionPadding={8} aria-label="Choose a date (BS)" className="z-50 w-80 max-w-[calc(100vw-1rem)] rounded-md border border-line bg-surface p-3 text-sm shadow-lg">
          <div className="mb-2 flex items-center gap-1">
            <Button variant="ghost" size="icon" aria-label="Previous month" onClick={() => show(shown.year, shown.month - 1)}><ChevronLeft /></Button>
            <Select aria-label="Month" className="min-w-0 flex-1" value={shown.month} onChange={(e) => show(shown.year, Number(e.target.value))}>
              {BS_MONTHS.map((name, i) => <option key={name} value={i + 1}>{name} ({BS_MONTHS_NEPALI[i]})</option>)}
            </Select>
            <Select aria-label="Year (BS)" className="w-20 shrink-0" value={shown.year} onChange={(e) => show(Number(e.target.value), shown.month)}>
              {BS_YEARS.map((year) => <option key={year}>{year}</option>)}
            </Select>
            <Button variant="ghost" size="icon" aria-label="Next month" onClick={() => show(shown.year, shown.month + 1)}><ChevronRight /></Button>
          </div>
          <p className="mb-2 text-center text-xs text-ink-2">{formatDate(first)} – {formatDate(addDays(first, count - 1))}</p>
          <div className="grid grid-cols-7 text-center text-xs text-ink-2" aria-hidden>{WEEKDAYS.map((d) => <span key={d} className={cn("py-1", d === "Sat" && "text-danger")}>{d}</span>)}</div>
          <div ref={grid} className="grid grid-cols-7 gap-0.5" onKeyDown={onKeyDown}>
            {Array.from({ length: count }, (_, i) => {
              const date = addDays(first, i);
              return (
                <button
                  key={date} type="button" data-date={date} disabled={blocked(date)} tabIndex={date === focused || blocked(focused) ? 0 : -1}
                  aria-label={`${formatBs(date)}, ${formatDate(date)}`} aria-pressed={date === value} aria-current={date === today ? "date" : undefined}
                  style={i === 0 ? { gridColumnStart: weekday(date) + 1 } : undefined} onClick={() => pick(date)}
                  className={cn("rounded py-1 leading-tight hover:bg-muted disabled:pointer-events-none disabled:opacity-35", date === today && "font-semibold text-brand", date === value && "bg-brand text-brand-ink hover:bg-brand")}
                >
                  {i + 1}<span className="block text-[10px] font-normal opacity-70">{Number(date.slice(8))}</span>
                </button>
              );
            })}
          </div>
          <div className="mt-2 flex justify-between">
            <Button variant="ghost" size="sm" disabled={!value} onClick={() => pick("")}>Clear</Button>
            <Button variant="ghost" size="sm" disabled={blocked(today)} onClick={() => pick(today)}>Today</Button>
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
