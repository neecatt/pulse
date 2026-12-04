import { formatNumber } from "@/lib/format";
import { axisPosition, axisScale, type HparamEffect } from "@/lib/runs";
import { cn } from "@/lib/utils";

import { Card } from "./Section";

interface HparamEffectsProps {
  effects: HparamEffect[];
  metric: string;
  /** Lower is better (losses); flips the colours otherwise. */
  lowerIsBetter: boolean;
  selected: number[];
  highlighted: number | null;
  onHighlight: (id: number | null) => void;
  onToggle: (id: number) => void;
}

const W = 240;
const H = 120;
const PAD = 8;
// Left margin for the metric's labels, so they never sit on a dot.
const GUTTER = 40;

/**
 * One small plot per hyperparameter that goes with the metric: each run a dot,
 * the parameter across and the metric up, with what it suggests in words.
 */
export function HparamEffects({ effects, metric, ...dots }: HparamEffectsProps) {
  const all = effects.flatMap((e) => e.points.map((p) => p.metric));
  const range = { min: Math.min(...all), max: Math.max(...all) };
  return (
    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
      {effects.map((effect) => (
        <Card key={effect.key} className="space-y-2 p-3">
          <div className="flex items-baseline justify-between gap-3">
            <span className="min-w-0 truncate font-mono text-xs" title={effect.key}>
              {effect.key}
            </span>
            <span className="shrink-0 text-[11px] text-muted-foreground">
              {strengthLabel(effect.strength)} link · {effect.points.length} runs
            </span>
          </div>
          <p className="text-xs text-muted-foreground">{finding(effect, metric)}</p>
          <EffectPlot effect={effect} range={range} {...dots} />
        </Card>
      ))}
    </div>
  );
}

function EffectPlot({
  effect,
  range,
  lowerIsBetter,
  selected,
  highlighted,
  onHighlight,
  onToggle,
}: Omit<HparamEffectsProps, "effects" | "metric"> & {
  effect: HparamEffect;
  range: { min: number; max: number };
}) {
  // Categories go best first, so the eye reads left to right from best.
  const scale =
    effect.kind === "category"
      ? { type: "category" as const, values: effect.groups.map((g) => g.value) }
      : axisScale(effect.points.map((p) => p.value));
  if (!scale) return null;
  const spread = range.max - range.min;
  const level = (metric: number) => (spread === 0 ? 0.5 : (metric - range.min) / spread);
  const x = (position: number) => GUTTER + position * (W - GUTTER - PAD);
  const y = (metric: number) => H - PAD - level(metric) * (H - 2 * PAD);
  const categories = scale.type === "category" ? scale.values : [];

  return (
    <div onPointerLeave={() => onHighlight(null)}>
      <div className="relative">
        <svg viewBox={`0 0 ${W} ${H}`} className="w-full">
          <rect
            x={GUTTER - PAD + 0.5}
            y={0.5}
            width={W - GUTTER + PAD - 1}
            height={H - 1}
            fill="none"
            stroke="var(--border)"
            rx={4}
          />
          {effect.kind === "category" &&
            effect.groups.map((group) => {
              const cx = x(axisPosition(scale, group.value) ?? 0.5);
              return (
                <line
                  key={group.value}
                  x1={cx - 14}
                  x2={cx + 14}
                  y1={y(group.mean)}
                  y2={y(group.mean)}
                  stroke="var(--muted-foreground)"
                  strokeWidth={2}
                >
                  <title>
                    {group.value}: average {formatNumber(group.mean)} over {group.count} runs
                  </title>
                </line>
              );
            })}
          {effect.points.map(({ run, value, metric }) => {
            const position = axisPosition(scale, value);
            if (position === null) return null;
            const active = highlighted === run.id || selected.includes(run.id);
            const badness = lowerIsBetter ? level(metric) : 1 - level(metric);
            return (
              <circle
                key={run.id}
                cx={x(position)}
                cy={y(metric)}
                r={active ? 5 : 3.5}
                fill={`color-mix(in oklch, var(--run) ${Math.round((1 - badness) * 100)}%, var(--fail))`}
                stroke={active ? "var(--foreground)" : "none"}
                opacity={highlighted === null || active ? 0.9 : 0.35}
                className="cursor-pointer"
                onPointerEnter={() => onHighlight(run.id)}
                onClick={() => onToggle(run.id)}
              >
                <title>
                  {run.name} ({run.slurm_id}): {String(value)} → {formatNumber(metric)}
                </title>
              </circle>
            );
          })}
        </svg>
        <span className="pointer-events-none absolute top-0.5 left-0 font-mono text-[10px] text-muted-foreground">
          {formatNumber(range.max)}
        </span>
        <span className="pointer-events-none absolute bottom-0.5 left-0 font-mono text-[10px] text-muted-foreground">
          {formatNumber(range.min)}
        </span>
      </div>
      <div
        className={cn(
          "mt-1 flex gap-2 pl-[16.6%] font-mono text-[10px] text-muted-foreground",
          categories.length === 1 ? "justify-center" : "justify-between",
        )}
      >
        {scale.type === "category" ? (
          categories.map((value) => (
            <span key={value} className="min-w-0 truncate" title={value}>
              {value}
            </span>
          ))
        ) : (
          <>
            <span>{formatNumber(scale.min)}</span>
            <span>{formatNumber(scale.max)}</span>
          </>
        )}
      </div>
    </div>
  );
}

function strengthLabel(strength: number): string {
  return strength >= 0.7 ? "Strong" : strength >= 0.5 ? "Clear" : "Weak";
}

function finding(effect: HparamEffect, metric: string): string {
  if (effect.kind === "number") {
    return `${effect.higherIsBetter ? "Higher" : "Lower"} values went with better ${metric}.`;
  }
  const [best, worst] = [effect.groups[0], effect.groups.at(-1)];
  if (!best || !worst) return "";
  return `Best with ${best.value} (average ${formatNumber(best.mean)}), worst with ${worst.value} (${formatNumber(worst.mean)}).`;
}
