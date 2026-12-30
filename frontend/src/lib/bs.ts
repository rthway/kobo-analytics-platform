import calendar from "./bs-calendar.json";

/** Bikram Sambat dates, calculated when shown. The app stores and sends Gregorian ISO dates only. */
export interface BsDate { year: number; month: number; day: number } // month 1-12

export const BS_MONTHS = ["Baisakh", "Jestha", "Ashadh", "Shrawan", "Bhadra", "Ashwin", "Kartik", "Mangsir", "Poush", "Magh", "Falgun", "Chaitra"];
export const BS_MONTHS_NEPALI = ["बैशाख", "जेठ", "असार", "साउन", "भदौ", "असोज", "कात्तिक", "मंसिर", "पुस", "माघ", "फागुन", "चैत"];
export const BS_YEARS = calendar.months.map((_, i) => calendar.first_year + i);

const DAY = 86_400_000;
const START = Date.parse(calendar.starts);
const iso = (time: number) => new Date(time).toISOString().slice(0, 10);
/** Days from START to the first day of each month, plus the end of the last one. */
const starts = [0];
for (const days of calendar.months.flat()) starts.push(starts.at(-1)! + days);
const index = (year: number, month: number) => (year - calendar.first_year) * 12 + month - 1;

export const daysInMonth = (year: number, month: number) => calendar.months[year - calendar.first_year]![month - 1]!;
export const toIso = ({ year, month, day }: BsDate) => iso(START + (starts[index(year, month)]! + day - 1) * DAY);

/** null outside the known calendar */
export function toBs(date: string | null | undefined): BsDate | null {
  const offset = date ? (Date.parse(date.slice(0, 10)) - START) / DAY : NaN;
  if (!(offset >= 0 && offset < starts.at(-1)!)) return null;
  let low = 0;
  let high = starts.length - 1;
  while (high - low > 1) {
    const middle = (low + high) >> 1;
    if (starts[middle]! <= offset) low = middle;
    else high = middle;
  }
  return { year: calendar.first_year + Math.floor(low / 12), month: (low % 12) + 1, day: offset - starts[low]! + 1 };
}

/** "15 Poush 2083 BS" */
export function formatBs(date: string | null | undefined): string {
  const bs = toBs(date);
  return bs ? `${bs.day} ${BS_MONTHS[bs.month - 1]} ${bs.year} BS` : "";
}

export const addDays = (date: string, days: number) => iso(Date.parse(date) + days * DAY);
/** The calendar day in Nepal (UTC+5:45) at a moment in time */
export const nepalDay = (time: string | number = Date.now()) => iso(new Date(time).getTime() + 345 * 60_000);
