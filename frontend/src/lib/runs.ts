import type { HparamValue, Job, Run } from "@/api/types";
import { MINUTE_MS } from "@/config/constants";

/** A column of the runs table. */
export type RunColumn =
  | { kind: "name" }
  | { kind: "state" }
  | { kind: "metric"; key: string }
  | { kind: "hparam"; key: string };

export type SortDirection = "asc" | "desc";

export function columnId(column: RunColumn): string {
  return "key" in column ? `${column.kind}:${column.key}` : column.kind;
}

export function columnValue(run: Run, column: RunColumn): HparamValue {
  switch (column.kind) {
    case "name":
      return run.name;
    case "state":
      return run.state;
    case "metric":
      return run.metric_stats[column.key]?.last ?? null;
    case "hparam":
      return run.hparams[column.key] ?? null;
  }
}

/** Sorted copy; missing values always go last. */
export function sortRuns(runs: Run[], column: RunColumn, direction: SortDirection): Run[] {
  const sign = direction === "asc" ? 1 : -1;
  return [...runs].sort((a, b) => {
    const x = columnValue(a, column);
    const y = columnValue(b, column);
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
    if (typeof x === "number" && typeof y === "number") return sign * (x - y);
    return sign * String(x).localeCompare(String(y), undefined, { numeric: true });
  });
}

// Values that name a run rather than configure it: job ids, commits, paths.
const IDENTIFIER_KEY =
  /(^|[._/-])(id|ids|uuid|commit|hash|sha|path|dir|root|file|host|port|date|time|timestamp)$/i;
const IDENTIFIER_VALUE = /\/|^[0-9a-f]{7,40}$/i;

function isIdentifier(runs: Run[], key: string): boolean {
  return (
    IDENTIFIER_KEY.test(key) ||
    runs.some((r) => typeof r.hparams[key] === "string" && IDENTIFIER_VALUE.test(r.hparams[key]))
  );
}

/** Hyperparameters whose values differ between runs, most-varied first; identifiers left out. */
export function varyingHparams(runs: Run[]): string[] {
  const keys = new Set(runs.flatMap((r) => Object.keys(r.hparams)));
  return [...keys]
    .filter((key) => !isIdentifier(runs, key))
    .map((key) => ({
      key,
      distinct: new Set(runs.map((r) => JSON.stringify(r.hparams[key]))).size,
    }))
    .filter(({ distinct }) => distinct > 1)
    .sort((a, b) => b.distinct - a.distinct || a.key.localeCompare(b.key))
    .map(({ key }) => key);
}

export interface Sweep<T extends Job = Job> {
  /** Unique across accounts, for React keys and expanded state. */
  key: string;
  /** The array id, or for a batch the first job's Slurm id (both go in /runs?sweep=). */
  id: string;
  /** A Slurm job array; otherwise a batch: same-named jobs submitted together. */
  array: boolean;
  name: string;
  tasks: T[];
}

// Same-named jobs submitted this close to each other form one batch, like the
// eight single-GPU jobs a loop of sbatch calls submits for one experiment.
const BATCH_GAP_MS = 5 * MINUTE_MS;

/** Job arrays and batches with at least two jobs, in first-seen order. */
export function groupSweeps<T extends Job>(jobs: T[]): Sweep<T>[] {
  const keyOf = new Map<number, { key: string; id: string; array: boolean }>();
  const loose = new Map<string, Job[]>();
  for (const job of jobs) {
    if (job.array_id) {
      const key = `${job.account_id}:a${job.array_id}`;
      keyOf.set(job.id, { key, id: job.array_id, array: true });
    } else if (job.submit_time) {
      const name = `${job.account_id}:${job.name}`;
      loose.set(name, [...(loose.get(name) ?? []), job]);
    }
  }
  for (const group of loose.values()) {
    const bySubmit = [...group].sort((a, b) => submitted(a) - submitted(b));
    let first: Job | undefined;
    let previous = -Infinity;
    for (const job of bySubmit) {
      if (!first || submitted(job) - previous > BATCH_GAP_MS) first = job;
      previous = submitted(job);
      keyOf.set(job.id, {
        key: `${job.account_id}:b${first.slurm_id}`,
        id: first.slurm_id,
        array: false,
      });
    }
  }

  const sweeps = new Map<string, Sweep<T>>();
  for (const job of jobs) {
    const group = keyOf.get(job.id);
    if (!group) continue;
    const sweep = sweeps.get(group.key) ?? {
      key: group.key,
      id: group.id,
      array: group.array,
      name: job.name,
      tasks: [],
    };
    sweep.tasks.push(job);
    sweeps.set(group.key, sweep);
  }
  return [...sweeps.values()].filter((s) => s.tasks.length > 1);
}

/** A row of the runs table: one run, or a batch/array of runs folded together. */
export type RunRow = { kind: "run"; run: Run } | { kind: "group"; sweep: Sweep<Run> };

/**
 * Sorted runs with each batch or array folded into one row, placed where its
 * first (best-sorted) run is; its runs keep their sorted order inside.
 */
export function groupRunRows(sorted: Run[]): RunRow[] {
  const sweepOf = new Map<number, Sweep<Run>>();
  for (const sweep of groupSweeps(sorted))
    for (const run of sweep.tasks) sweepOf.set(run.id, sweep);
  const shown = new Set<Sweep<Run>>();
  const rows: RunRow[] = [];
  for (const run of sorted) {
    const sweep = sweepOf.get(run.id);
    if (!sweep) rows.push({ kind: "run", run });
    else if (!shown.has(sweep)) {
      shown.add(sweep);
      rows.push({ kind: "group", sweep });
    }
  }
  return rows;
}

/** What a folded row shows for a column: the shared value, a numeric range, or a count. */
export type GroupValue =
  | { kind: "same"; value: HparamValue }
  | { kind: "range"; min: number; max: number }
  | { kind: "mixed"; count: number };

export function groupValue(runs: Run[], column: RunColumn): GroupValue {
  const values = runs.map((r) => columnValue(r, column)).filter((v) => v !== null);
  const distinct = new Set(values.map((v) => JSON.stringify(v)));
  if (distinct.size <= 1) return { kind: "same", value: values[0] ?? null };
  if (values.every((v) => typeof v === "number")) {
    return { kind: "range", min: Math.min(...values), max: Math.max(...values) };
  }
  return { kind: "mixed", count: distinct.size };
}

function submitted(job: Job): number {
  return Date.parse(job.submit_time ?? "");
}

export type AxisScale =
  | { type: "linear"; min: number; max: number }
  | { type: "log"; min: number; max: number }
  | { type: "category"; values: string[] };

/**
 * Pick a scale for an axis: log for positive numbers spanning 100x or more
 * (learning rates, weight decay), linear for other numbers, categories for text.
 */
export function axisScale(values: HparamValue[]): AxisScale | null {
  const present = values.filter((v): v is Exclude<HparamValue, null> => v !== null);
  if (present.length === 0) return null;
  if (present.every((v) => typeof v === "number")) {
    const numbers = present as number[];
    const min = Math.min(...numbers);
    const max = Math.max(...numbers);
    return min > 0 && max / min >= 100 ? { type: "log", min, max } : { type: "linear", min, max };
  }
  const values_ = [...new Set(present.map(String))].sort((a, b) =>
    a.localeCompare(b, undefined, { numeric: true }),
  );
  return { type: "category", values: values_ };
}

/** Position of a value on an axis, 0 (bottom) to 1 (top); null if missing. */
export function axisPosition(scale: AxisScale, value: HparamValue): number | null {
  if (value === null) return null;
  if (scale.type === "category") {
    const i = scale.values.indexOf(String(value));
    return scale.values.length > 1 ? i / (scale.values.length - 1) : 0.5;
  }
  if (typeof value !== "number") return null;
  if (scale.max === scale.min) return 0.5;
  if (scale.type === "log") {
    return Math.log(value / scale.min) / Math.log(scale.max / scale.min);
  }
  return (value - scale.min) / (scale.max - scale.min);
}

// Fewer runs than this can't say what a hyperparameter does.
const MIN_EFFECT_RUNS = 4;
// Weaker links than this are noise at sweep sizes.
const MIN_EFFECT = 0.3;
const MAX_CATEGORIES = 6;
// A random seed only adds noise; any link to it is chance or a sweep's ordering.
const SEED_KEY = /(^|[._/-])seed$/i;

/**
 * Runs of one experiment, which can be compared: the most common job name
 * among runs reporting the metric. Different jobs differ in everything at once.
 */
export function comparableRuns(runs: Run[], metric: string): Run[] {
  const byName = new Map<string, Run[]>();
  for (const run of runs) {
    if (run.metric_stats[metric] === undefined) continue;
    byName.set(run.name, [...(byName.get(run.name) ?? []), run]);
  }
  return [...byName.values()].sort((a, b) => b.length - a.length)[0] ?? [];
}

/** A run's hyperparameter value and its metric, as one dot of an effect plot. */
export interface EffectPoint {
  run: Run;
  value: Exclude<HparamValue, null>;
  metric: number;
}

/**
 * How one hyperparameter goes with the metric: rank correlation for numbers,
 * correlation ratio for categories. Both run from 0 (no link) to 1.
 */
export type HparamEffect = {
  key: string;
  strength: number;
  points: EffectPoint[];
} & (
  | { kind: "number"; higherIsBetter: boolean }
  | { kind: "category"; groups: { value: string; mean: number; count: number }[] }
);

/** Hyperparameters that go with a better or worse metric, strongest first. */
export function hparamEffects(runs: Run[], metric: string, lowerIsBetter: boolean): HparamEffect[] {
  const scored = runs.filter((r) => r.metric_stats[metric] !== undefined);
  const keys = new Set(scored.flatMap((r) => Object.keys(r.hparams)));
  const effects: HparamEffect[] = [];
  for (const key of keys) {
    if (SEED_KEY.test(key) || isIdentifier(scored, key)) continue;
    const points = scored.flatMap((run): EffectPoint[] => {
      const value = run.hparams[key];
      const last = run.metric_stats[metric]?.last;
      return value === null || value === undefined || last === undefined
        ? []
        : [{ run, value, metric: last }];
    });
    if (points.length < MIN_EFFECT_RUNS) continue;
    // Higher goodness is better either way.
    const goodness = points.map((p) => (lowerIsBetter ? -p.metric : p.metric));
    const effect = points.every((p) => typeof p.value === "number")
      ? numberEffect(key, points, goodness)
      : categoryEffect(key, points, goodness, lowerIsBetter);
    if (effect && effect.strength >= MIN_EFFECT) effects.push(effect);
  }
  return effects.sort((a, b) => b.strength - a.strength || a.key.localeCompare(b.key));
}

function numberEffect(key: string, points: EffectPoint[], goodness: number[]): HparamEffect | null {
  const values = points.map((p) => p.value as number);
  if (new Set(values).size < 2) return null;
  const rho = correlation(ranks(values), ranks(goodness));
  return { key, strength: Math.abs(rho), points, kind: "number", higherIsBetter: rho > 0 };
}

function categoryEffect(
  key: string,
  points: EffectPoint[],
  goodness: number[],
  lowerIsBetter: boolean,
): HparamEffect | null {
  const byValue = new Map<string, number[]>();
  points.forEach((p, i) => {
    const value = String(p.value);
    byValue.set(value, [...(byValue.get(value) ?? []), goodness[i] ?? 0]);
  });
  // Each value needs runs to compare, on average two or more.
  if (byValue.size < 2 || byValue.size > MAX_CATEGORIES || byValue.size * 2 > points.length) {
    return null;
  }
  const mean = average(goodness);
  const total = goodness.reduce((sum, g) => sum + (g - mean) ** 2, 0);
  if (total === 0) return null;
  let between = 0;
  for (const group of byValue.values()) between += group.length * (average(group) - mean) ** 2;
  const groups = [...byValue]
    .map(([value, group]) => ({ value, goodness: average(group), count: group.length }))
    .sort((a, b) => b.goodness - a.goodness)
    .map(({ value, goodness: g, count }) => ({ value, mean: lowerIsBetter ? -g : g, count }));
  return { key, strength: Math.sqrt(between / total), points, kind: "category", groups };
}

/** Ranks from 0, ties sharing their average rank. */
function ranks(values: number[]): number[] {
  const order = values.map((v, i) => [v, i] as const).sort((a, b) => a[0] - b[0]);
  const result = new Array<number>(values.length);
  for (let start = 0; start < order.length;) {
    let end = start;
    while (end + 1 < order.length && order[end + 1]?.[0] === order[start]?.[0]) end++;
    for (let i = start; i <= end; i++) result[order[i]?.[1] ?? 0] = (start + end) / 2;
    start = end + 1;
  }
  return result;
}

function correlation(x: number[], y: number[]): number {
  const mx = average(x);
  const my = average(y);
  let sxy = 0;
  let sxx = 0;
  let syy = 0;
  x.forEach((xi, i) => {
    const yi = y[i] ?? 0;
    sxy += (xi - mx) * (yi - my);
    sxx += (xi - mx) ** 2;
    syy += (yi - my) ** 2;
  });
  return sxx === 0 || syy === 0 ? 0 : sxy / Math.sqrt(sxx * syy);
}

function average(values: number[]): number {
  return values.reduce((sum, v) => sum + v, 0) / values.length;
}
