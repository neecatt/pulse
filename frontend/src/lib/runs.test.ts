import { describe, expect, it } from "vitest";

import type { Job, Run } from "@/api/types";

import {
  axisPosition,
  axisScale,
  comparableRuns,
  groupRunRows,
  groupSweeps,
  groupValue,
  hparamEffects,
  sortRuns,
  varyingHparams,
} from "./runs";

function run(id: number, hparams: Run["hparams"], loss?: number): Run {
  return {
    id,
    name: `run-${id}`,
    state: "RUNNING",
    hparams,
    metric_stats: loss === undefined ? {} : { loss: { last: loss, min: loss, max: loss } },
  } as Run;
}

describe("varyingHparams", () => {
  it("keeps keys that differ, most varied first", () => {
    const runs = [
      run(1, { lr: 0.1, seed: 1, model: "vit", bs: 32 }),
      run(2, { lr: 0.01, seed: 2, model: "vit", bs: 32 }),
      run(3, { lr: 0.001, seed: 2, model: "vit" }),
    ];
    expect(varyingHparams(runs)).toEqual(["lr", "bs", "seed"]);
  });

  it("leaves out job ids, commits and paths", () => {
    const runs = [
      run(1, { lr: 0.1, "job.slurm_job_id": 5015913, "job.commit": "f91c628", out: "/tmp/1" }),
      run(2, { lr: 0.2, "job.slurm_job_id": 5126270, "job.commit": "7bfaf5b", out: "/tmp/2" }),
    ];
    expect(varyingHparams(runs)).toEqual(["lr"]);
  });
});

describe("sortRuns", () => {
  const runs = [run(1, { lr: 0.1 }, 0.5), run(2, { lr: 0.01 }), run(3, { lr: 0.001 }, 0.2)];

  it("sorts numbers and puts missing values last", () => {
    const byLoss = sortRuns(runs, { kind: "metric", key: "loss" }, "asc").map((r) => r.id);
    expect(byLoss).toEqual([3, 1, 2]);
    const desc = sortRuns(runs, { kind: "metric", key: "loss" }, "desc").map((r) => r.id);
    expect(desc).toEqual([1, 3, 2]);
  });

  it("sorts names naturally", () => {
    const named = [
      { ...runs[0]!, name: "sweep-10" },
      { ...runs[1]!, name: "sweep-9" },
    ] as Run[];
    expect(sortRuns(named, { kind: "name" }, "asc").map((r) => r.name)).toEqual([
      "sweep-9",
      "sweep-10",
    ]);
  });
});

describe("axis scales", () => {
  it("uses log for values spanning orders of magnitude", () => {
    const scale = axisScale([1e-4, 1e-3, 1e-2]);
    expect(scale).toEqual({ type: "log", min: 1e-4, max: 1e-2 });
    expect(axisPosition(scale!, 1e-3)).toBeCloseTo(0.5);
  });

  it("uses linear otherwise, and categories for text", () => {
    expect(axisScale([16, 32, 64])?.type).toBe("linear");
    const category = axisScale(["sgd", "adamw", "adam"]);
    expect(category).toEqual({ type: "category", values: ["adam", "adamw", "sgd"] });
    expect(axisPosition(category!, "adamw")).toBe(0.5);
    expect(axisPosition(category!, null)).toBeNull();
    expect(axisScale([null, null])).toBeNull();
  });
});

describe("groupSweeps", () => {
  const job = (
    id: number,
    array_id: string | null,
    account_id = 1,
    submit = "2026-01-01T10:00:00Z",
  ) =>
    ({
      id,
      slurm_id: String(100 + id),
      name: "lr-sweep",
      array_id,
      account_id,
      submit_time: submit,
    }) as Job;

  it("groups array tasks per account and skips lone tasks", () => {
    const sweeps = groupSweeps([job(1, "7"), job(2, "7"), job(4, "8"), job(5, "7", 2)]);
    expect(sweeps).toHaveLength(1);
    expect(sweeps[0]).toMatchObject({ id: "7", array: true });
    expect(sweeps[0]?.tasks.map((t) => t.id)).toEqual([1, 2]);
  });

  it("batches same-named jobs submitted together", () => {
    const sweeps = groupSweeps([
      job(3, null, 1, "2026-01-01T10:00:02Z"),
      job(2, null, 1, "2026-01-01T10:00:01Z"),
      job(1, null, 1, "2026-01-01T09:00:00Z"), // an hour earlier: on its own
      job(6, null, 2, "2026-01-01T10:00:01Z"), // another account
      { ...job(7, null), name: "eval" }, // another name
    ]);
    expect(sweeps).toHaveLength(1);
    expect(sweeps[0]).toMatchObject({ id: "102", array: false, name: "lr-sweep" });
    expect(sweeps[0]?.tasks.map((t) => t.id)).toEqual([3, 2]);
  });
});

describe("groupRunRows", () => {
  const batched = (id: number, name: string, loss: number) =>
    ({
      ...run(id, { lr: 0.1 }, loss),
      name,
      slurm_id: String(id),
      account_id: 1,
      array_id: null,
      submit_time: "2026-01-01T10:00:00Z",
    }) as Run;

  it("folds a batch into one row where its best run sorts", () => {
    const sorted = [batched(1, "a", 0.1), batched(2, "b", 0.2), batched(3, "a", 0.3)];
    const rows = groupRunRows(sorted);
    expect(rows.map((r) => (r.kind === "run" ? r.run.id : r.sweep.tasks.map((t) => t.id)))).toEqual(
      [[1, 3], 2],
    );
  });
});

describe("groupValue", () => {
  const runs = [
    run(1, { lr: 0.1, opt: "adam", bs: 32 }, 0.5),
    run(2, { lr: 0.3, opt: "sgd", bs: 32 }),
  ];

  it("shows a shared value, a numeric range, or how many values differ", () => {
    expect(groupValue(runs, { kind: "hparam", key: "bs" })).toEqual({ kind: "same", value: 32 });
    expect(groupValue(runs, { kind: "hparam", key: "lr" })).toEqual({
      kind: "range",
      min: 0.1,
      max: 0.3,
    });
    expect(groupValue(runs, { kind: "hparam", key: "opt" })).toEqual({ kind: "mixed", count: 2 });
    expect(groupValue(runs, { kind: "metric", key: "loss" })).toEqual({ kind: "same", value: 0.5 });
  });
});

describe("hparamEffects", () => {
  it("ranks numbers by how they go with the metric", () => {
    const runs = [
      run(1, { lr: 1e-4, bs: 32, seed: 0, "job.slurm_job_id": 1 }, 0.9),
      run(2, { lr: 1e-3, bs: 64, seed: 1, "job.slurm_job_id": 2 }, 0.5),
      run(3, { lr: 1e-2, bs: 64, seed: 2, "job.slurm_job_id": 3 }, 0.3),
      run(4, { lr: 1e-1, bs: 32, seed: 3, "job.slurm_job_id": 4 }, 0.2),
    ];
    const effects = hparamEffects(runs, "loss", true);
    expect(effects.map((e) => e.key)).toEqual(["lr"]);
    expect(effects[0]).toMatchObject({ kind: "number", strength: 1, higherIsBetter: true });
    // Accuracy-like metrics: higher is better, so the direction flips.
    expect(hparamEffects(runs, "loss", false)[0]).toMatchObject({ higherIsBetter: false });
  });

  it("finds the best category and skips one-off values", () => {
    const runs = [
      run(1, { opt: "adam", tag: "a" }, 0.2),
      run(2, { opt: "adam", tag: "b" }, 0.3),
      run(3, { opt: "sgd", tag: "c" }, 0.8),
      run(4, { opt: "sgd", tag: "d" }, 0.9),
    ];
    const [effect, ...rest] = hparamEffects(runs, "loss", true);
    expect(rest).toEqual([]);
    const groups = effect?.kind === "category" ? effect.groups : [];
    expect(groups.map((g) => [g.value, g.count])).toEqual([
      ["adam", 2],
      ["sgd", 2],
    ]);
    expect(groups[1]?.mean).toBeCloseTo(0.85);
    expect(effect?.strength).toBeGreaterThan(0.9);
  });

  it("needs enough runs with the metric", () => {
    const runs = [run(1, { lr: 1 }, 0.1), run(2, { lr: 2 }, 0.2), run(3, { lr: 3 }, 0.3)];
    expect(hparamEffects([...runs, run(4, { lr: 4 })], "loss", true)).toEqual([]);
  });
});

describe("comparableRuns", () => {
  it("keeps the most common job name among runs with the metric", () => {
    const runs = [
      { ...run(1, {}, 0.1), name: "train" },
      { ...run(2, {}, 0.2), name: "train" },
      { ...run(3, {}, 0.3), name: "eval" },
      { ...run(4, {}), name: "eval" },
      { ...run(5, {}), name: "eval" },
    ] as Run[];
    expect(comparableRuns(runs, "loss").map((r) => r.id)).toEqual([1, 2]);
  });
});
