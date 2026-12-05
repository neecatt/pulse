# Progress

Running log of what has been built, newest first. Each entry names the branch
it landed on.

## 2026-12-05 — README for 0.4 (`docs/readme-0.4`)

- A "New in 0.4" section at the top of the README, with a phone-sized image of
  the new features, and the feature text updated (Pulse is no longer described
  as read-only; it names its one write, Cancel job).
- All README screenshots retaken from the simulated cluster, light and dark:
  the jobs list, a job page, a sweep's runs and the phone view.
- The simulated cluster gains `llama-13b-sft`, a job that waits about five
  hours in the queue, so the demo shows a start estimate outside a sweep.

## 2026-12-05 — Cancel a job (`feat/cancel-job`)

- `POST /api/jobs/{id}/cancel` (owner only, queued or running jobs) runs
  `scancel` through `SlurmClient.cancel`: over SSH with the id checked against
  `SAFE_JOB_ID`, or on the simulated cluster, which remembers the cancel so the
  demo job ends as CANCELLED. Then it triggers a poll, so the new state and the
  usual "was cancelled" alert arrive within seconds.
- Agent accounts: the request is stored (`Job.cancel_requested_at`) and listed
  in the next report's ack (`cancel`); the agent runs `scancel` on ids that pass
  its own `SAFE_JOB_ID` check. Requests clear when the job ends, or after
  10 minutes (`CANCEL_REQUEST_SECONDS`).
- Job page: a "Cancel job" button for the owner, with a confirmation whose
  buttons can't be confused ("Keep running" / "Cancel job"). It shows
  "Cancelling…" until Slurm reports the job ended.
- The docs no longer call Pulse read-only; they name this one write.

## 2026-12-04 — Queue start estimates (`feat/queue-start`)

- While an account has pending jobs, each poll also runs one
  `squeue -t PENDING -o '%i|%S|%r'` (the agent does the same and sends the raw
  output). `parsing.with_queue_info` adds the scheduler's expected start
  (`Job.expected_start`) and, when sacct gave none, the pending reason.
  Failures are ignored: estimates are a bonus.
- Queued rows show "starts ~19:26", sweeps "2 queued · next ~19:26". The job
  page says when Slurm expects the job to start and explains common reasons in
  plain words (`PENDING_REASONS`; QOS/association limits share one line).
  Estimates already in the past are hidden as stale.
- Older agents don't send `squeue`; their jobs just have no estimate.

## 2026-12-04 — Unused GPU alert (`feat/idle-gpu-alert`)

- Each GPU of a running job is tracked on its own (`Job.gpu_idle_since`, keyed
  `node/index`): it counts as idle while every reading is below 5% use, and one
  busy reading resets it. Averages would hide the common waste, a job that asks
  for 4 GPUs and uses one.
- "GPUs unused" (`job_idle_gpu`) fires once when any GPU stays idle for the
  user's window (new setting, default 20 min, `PULSE_IDLE_GPU_MINUTES`), and
  re-arms once they're all busy again. The message counts them: "6 of 8 GPUs
  unused for 20+ minutes".
- Job rows show "4 GPUs unused" under the state; the job page explains the
  likely cause: all idle (hung or loading data) or some idle (asked for more
  than the code uses).
- The simulated `diffusion-ft` now uses one GPU per node; the hung `rl-ppo`
  shows the all-idle case.

## 2026-12-04 — Finish forecast (`feat/finish-forecast`)

- Running jobs that print `epoch a/b` get a forecast end of training
  (`Job.finish_at`). The poller marks when the epoch moves on, keeping the first
  and latest mark with the share done; the pace between them leaves out
  start-up. With one mark it falls back to the pace since the job started.
  Marks reset when the epoch goes backwards (a restart).
- A new alert, "Won't finish in time" (`job_overrun`), fires once when the
  measured pace needs more than the time limit plus 5%. It needs two marks, so a
  slow start alone never triggers it.
- Job rows show "done ~14:20" or "over limit" under the state; the job page says
  when training should end, or how long it needs against its limit.
- The simulated cluster gains `bert-pretrain`, which trains too slowly for its
  8 h limit.
- Step-only jobs (no `epoch a/b`) have no forecast yet.

## 2026-12-04 — Phone UX fixes (`fix/mobile-ux`)

- Runs on phones: the run name stays pinned while the table scrolls sideways,
  and the state column becomes a dot beside it, so the metric is visible at once
  instead of off-screen.
- Job page: live status, time used and the key numbers come first; tags, notes
  and sharing move to a Notes section below the charts.
- Job rows on phones drop the partition so the epoch fits, and the time bar is
  labelled ("10m / 8h 00m").
- After an account is linked, the Jobs page offers "Turn on alerts" (or, on an
  iPhone browser tab, how to add Pulse to the Home Screen), dismissible per
  device, instead of leaving it halfway down Settings.
- Failures, stalls, NaN and diverging-loss events are tinted in Activity so they
  stand out from routine starts and finishes.
- Tab bar labels truncate instead of overflowing on narrow phones.

## 2026-12-04 — What goes with a better metric (`feat/hparam-effects`)

- The runs page's parallel-coordinates chart picked its axes by how many values
  they had, so it drew job ids, commits and output paths, and crossed every line
  over every other: nothing could be read from it.
- `HparamEffects` replaces it: one small scatter plot per hyperparameter that
  goes with the primary metric (each run a dot, the parameter across, the metric
  up) and the finding in words ("Lower values went with better loss", "Best
  with adamw (average 0.21), worst with sgd (0.48)"), strongest first.
- `hparamEffects` ranks them by rank correlation for numbers and correlation
  ratio for categories, over the runs of one experiment only (the most common
  job name, `comparableRuns`), with at least four runs. Identifiers (ids,
  commits, hashes, paths) and seeds are left out; when nothing clears the bar
  the section is hidden.
- The runs table's automatic columns skip the same identifiers.

## 2026-12-03 — Metric files belong to the job that wrote them (`fix/metric-file-ownership`)

- Discovery took the eight newest metric files anywhere under a job's working
  directory, so jobs sharing a project folder inherited each other's curves: a
  `papyrus-predict` run showed the last training run's `val/loss`, and plateau
  alerts said "no improvement for 111h" a minute after a job started, because
  the best value was days old.
- `own_files` decides which found files are the job's: those in a folder named
  after its Slurm job id (then only those), never those in a folder named after
  another of the user's jobs, and otherwise only metric files written since it
  started (config files are exempt). The SSH client and the agent apply the same
  rule before the newest-files limit; a test keeps them equal.
- A plateau is measured from the later of the best value and the job's start, so
  it can't outlast the job whatever its files say.
- Already stored metrics of affected jobs stay as they were; points don't record
  their source file, so they can't be separated after the fact.

## 2026-12-03 — Release 0.3.7

- Assistant chats work like a chat app on phones: full screen above the
  keyboard, Stop in the composer, queued prompts, and the back gesture closes
  the open conversation (#93).
- Published as `neecat/pulse:0.3.7`, `:0.3`, `:latest` and `:staging`.

## 2026-12-03 — Chat stop button and phone layout (`feat/chat-stop-mobile`)

- **Stop** now replaces Send in the composer while Claude or Codex works (it
  was a header button that scrolled out of reach). The prompt stays editable
  meanwhile, so the next message can be typed during a turn.
- On phones a conversation opens full screen like a chat app: a back button,
  messages that scroll on their own, and the composer pinned above the
  keyboard (sized from `visualViewport`, since iOS keeps the layout viewport
  when the keyboard opens). The page behind stops scrolling, and the prompt
  uses 16px text so iOS doesn't zoom in. Approvals appear inline at the end
  of the conversation.
- On wider screens the chat is a fixed-height card beside the list, scrolled
  into view when opened so the composer is always visible.
- The open conversation, cluster and assistant are in the URL
  (`/assistants?provider=claude&chat=…`), so the phone's back gesture closes
  the chat instead of leaving the page, and a reload keeps it open.
- The conversation stays pinned to the newest message when it is resized
  (the keyboard opening, the prompt box growing), not only when text arrives.
- A prompt sent during a turn waits above the composer and goes out when the
  turn ends; Stop puts it back in the box. While scrolled up, a bar points to
  a waiting approval.
- Back navigation was measured (CPU slowed 4×, 360 jobs): the previous page
  paints in under 150 ms with no long tasks and its scroll position restored on
  the first frame, so no app-side cause for slow back gestures was found.

## 2026-11-26 — Release 0.3.6

- Assistant chats get a Permissions picker (Ask first, Accept edits, Don't ask)
  and an Always allow button on approvals (#91).
- Published as `neecat/pulse:0.3.6`, `:0.3`, `:latest` and `:staging`.

## 2026-11-26 — Assistant permission modes (`feat/assistant-permission-modes`)

- Approving every command one by one was tiring, so the chat gets Claude Code's
  own controls. A **Permissions** picker under the prompt offers Ask first,
  Accept edits and Don't ask; Claude restarts with `--resume` in `default`,
  `acceptEdits` or `bypassPermissions`, and Codex gets the matching approval
  policy (`untrusted`, `on-request`, `never`) in the same sandbox. The choice is
  remembered per assistant on the device, and the default is still Ask first.
- Approval cards get **Always allow**: Claude applies the rule its terminal
  prompt suggests (for example `Bash(sbatch:*)` in the project's local
  settings), and Codex accepts for the session. Audited as `approval_always`.

## 2026-11-24 — Release 0.3.5

- Failed jobs show why they failed, in alerts and on the job page, and
  hyperparameters are grouped into searchable cards (#89).
- Published as `neecat/pulse:0.3.5`, `:0.3`, `:latest` and `:staging`.

## 2026-11-24 — Failure reasons and grouped hyperparameters (`feat/failure-reasons`)

- A job that fails gets its output read once more, stderr included, right
  after Pulse sees it fail (at most 8 per poll; the server tells the agent which
  failures it already has). `failure_summary` picks the reason from the end:
  the exception raised (skipping launcher wrappers like `ChildFailedError`), an
  out-of-memory kill, or the last error line.
- The failed-job notification and event say why ("eval failed —
  torch.OutOfMemoryError: CUDA out of memory…", cluster login hidden), and the
  job page opens with a "Why it failed" card showing the lines before the
  error, plus an "Errors" tail when stderr has its own file. The demo's failing
  job ends with a CUDA OOM traceback.
- Hyperparameters are grouped by their first key segment (`trainer`, `model`,
  …) into compact cards in config order, with short keys, dimmed nested paths,
  long values and lists under their key, "Show all" past 10 rows and a search
  over keys and values. Comparisons get the same groups as table headings.

## 2026-11-23 — Release 0.3.4

- The Runs table folds job batches and arrays into expandable rows, and batch
  chips show their submit time (#87).
- Published as `neecat/pulse:0.3.4`, `:0.3`, `:latest` and `:staging`.

## 2026-11-23 — Grouped runs table (`feat/runs-grouped`)

- The Runs table folds each job array or batch of same-named jobs into one
  expandable row, placed where its best run sorts. The row shows the state
  counts and, per column, the shared value, a numeric range or how many
  values differ. Inside one sweep's view rows stay flat.
- Batch chips on the Runs page show their submit time, so several batches of
  one job name can be told apart.

## 2026-11-17 — Release 0.3.3

- Cache headers so browsers pick up new releases, job stats for jobs without
  epochs and for finished jobs, and a tidier hyperparameter grid (#85).
- Published as `neecat/pulse:0.3.3`, `:0.3`, `:latest` and `:staging`.

## 2026-11-17 — New releases reach browsers, job stats, tidy hyperparameters (`fix/job-stats-and-hparams`)

- The server sends `Cache-Control`: `no-cache` for `index.html`, client routes
  and `sw.js`, and a year-long `immutable` cache for hashed `assets/`. Without
  it browsers cached `index.html` by heuristic and kept running the previous
  release after an update (0.3.2 was live, but open browsers still loaded
  0.3.0's bundle).
- Job stats: jobs that count iterations instead of logging `epoch a/b` show
  the latest training step; finished jobs show average GPU utilisation and
  peak GPU memory over the run instead of "—".
- Hyperparameters: short values sit two to a row on wide screens, long ones
  (paths, sentences) get full-width rows below.

## 2026-11-17 — Release 0.3.2

- Charts grouped by section with seeds drawn in one chart, same-named jobs
  submitted together stacked in the jobs list, and stacked activity (#83).
- Published as `neecat/pulse:0.3.2`, `:0.3`, `:latest` and `:staging`.

## 2026-11-17 — Grouped charts, job batches, stacked activity (`feat/grouped-charts-and-batches`)

- Job charts are grouped like W&B: collapsible sections by the first two path
  segments ("train/rl"), and a metric repeated over seeds or ranks
  (`…_s0/loss`, `…_s1/loss`) is one chart with a line per seed. A real job's
  144 training curves became 48 charts in four sections.
- Same-named jobs on one account submitted within 5 minutes of each other (a
  loop of `sbatch` calls, e.g. one job per GPU) collapse into one row in the
  jobs list, like job arrays already did, and get their own chip on the Runs
  page. Before, only Slurm job arrays were grouped, so this never happened
  with real submissions.
- Activity and the home page's recent activity stack repeated events (one
  kind, same job name, each within 30 minutes of the next) into one row that
  expands to the single events.

## 2026-11-17 — Release 0.3.1

- The compact job page: single-value metrics in a table, collapsible metric
  groups, readable hyperparameters and a usable phone layout (#81).
- Published as `neecat/pulse:0.3.1`, `:0.3`, `:latest` and `:staging`.

## 2026-11-17 — Compact job page (`fix/job-page-density`)

- Metrics logged once (final eval and benchmark scores) are listed in a
  compact "Final values" table instead of one empty chart each. A real job
  with 504 metrics (360 of them single values) went from 61,000 px to under
  4,000 px tall.
- Metric groups collapse (the first is open, or all when there are few),
  show 6 charts until "Show all", drop the group prefix from titles and use
  three columns on wide screens. Filtering opens every matching group.
- Hyperparameters: lists render as chips instead of JSON, lists the server cut
  short keep their complete items and end in "…", text wraps at word
  boundaries, and keys stay beside values on phones.
- Phones: shorter charts, system charts two per row, and the name column of
  the compare tables stays pinned while scrolling sideways.

## 2026-11-14 — Release 0.3.0

- Claude Code and Codex in a built-in chat (model and thinking level, approvals,
  saved conversations), fewer assistant confirmations, the cluster edge-case
  fixes, staging auto-updates and the assistants on the landing page.
- Published as `neecat/pulse:0.3.0`, `:0.3`, `:latest` and `:staging`.

## 2026-11-14 — Assistants on the landing page (`feat/landing-assistants`)

- The public front page has a "New" link at the top and a Cluster assistants
  section: what Claude Code and Codex do in Pulse, and a still of a chat asking
  to submit a job, drawn like the real chat. The section and the footer link
  to the assistants guide.
- The README describes the built-in Claude chat instead of Remote Control.

## 2026-11-14 — Pre-release 0.3.0-rc.5

- Model and thinking-level pickers in the chat (#75), fewer assistant
  confirmations (#76) and the cluster edge-case fixes (#77).
- Published as `neecat/pulse:0.3.0-rc.5` and `:staging`; `latest` stays on 0.2.6.

## 2026-11-14 — Cluster edge cases (`fix/cluster-edge-cases`)

- Running jobs' logs and metrics are read three at a time
  (`TELEMETRY_CONCURRENCY`). Before, every running job ran its commands at once
  on one connection, so with more than about ten, sshd's `MaxSessions` refused
  the rest and their logs, metrics and GPU numbers went blank.
- Assistants ignore whatever a cluster's login script prints before the CLI's
  JSON (quota banners, module messages), which used to break sign-in checks,
  saved conversations and chats with misleading errors.
- `REQUEUE_HOLD`, `STOPPED`, `STAGE_OUT`, `SIGNALING` and other Slurm states
  map to pending, running or cancelled instead of failed, so they no longer
  send false failure alerts.

## 2026-11-14 — Fewer confirmations for assistants (`fix/assistant-reauth`)

- Connecting an assistant accepts a sign-in or confirmation from the last eight
  hours (`ASSISTANT_VERIFIED_SECONDS`) instead of ten minutes. Once a browser is
  connected, starting, resuming and signing in reuse its connection grant.
- The confirmation box only appears next to Connect, not above an open chat.
  Passkey and password changes keep the ten-minute rule.

## 2026-11-14 — Model and thinking level in the chat (`feat/assistant-model-picker`)

- Under the prompt, pick the model and thinking level for the next message, from
  the lists the cluster's CLI reports (`model/list` for Codex, Claude's
  initialize response). The choice is remembered per assistant on the device,
  and the server only passes on models and levels the CLI offers.
- Claude restarts the conversation's CLI with `--resume --model --effort` when
  the choice changes; the conversation keeps its context. Codex gets `model` and
  `effort` on `turn/start`.
- CLI processes now end by closing their input first, and are cut off only if
  they don't exit within three seconds.

## 2026-11-14 — Assistant chat reads like Claude's (`fix/chat-autoscroll`), pre-release 0.3.0-rc.4

- The chat follows replies as they stream (and stops while you scroll up to read).
- Replies render as Markdown (lists, code blocks with copy, tables, quotes);
  links only open web and mail addresses. Your messages sit in a bubble, tool
  calls are one-line steps with their output on demand, and Enter sends where
  there's a keyboard.
- Published as `neecat/pulse:0.3.0-rc.4` and `:staging`; `latest` stays on 0.2.6.

## 2026-11-14 — Pre-release 0.3.0-rc.3

- The built-in Claude Code chat, clean conversation titles and the `staging`
  tag. Published as `neecat/pulse:0.3.0-rc.3` and `:staging`; `latest` stays on
  0.2.6 until the assistants are confirmed on a real cluster.

## 2026-11-14 — Claude Code chat inside Pulse (`feat/claude-chat`)

- Claude Code now uses the same in-app chat as Codex: prompts, streamed replies,
  and approval cards for commands, file edits, questions and plans. Each open
  conversation runs the cluster's unmodified CLI headlessly (`claude -p`,
  stream-json) with Pulse as its permission prompt. This replaces the Remote
  Control hand-off; Claude's native `claude auth login` stays for sign-in, and an
  API key on the cluster works too.
- Codex and Claude share one chat model (`services/chat.py`) and one set of
  routes (`/api/assistants/{account}/…?provider=codex|claude`).
- Saved Claude conversations show Claude's own titles (or the first thing you
  typed, without injected IDE or command text), and conversations that were
  continued in a newer one aren't listed twice. Live and saved messages share ids,
  so reopening a chat never duplicates what streamed.
- Checked end to end against the real Claude CLI over SSH: an approved command
  runs, a declined one doesn't, and a resumed chat keeps its context.

## 2026-11-14 — A staging channel (`feat/staging-channel`)

- Every release now also moves `neecat/pulse:staging`, so a staging deployment
  follows the newest build (release candidates included) while production
  follows `:latest`, with no version to change by hand.
- `PULSE_RELEASE_HOOK` (optional, in the maintainer's shell) redeploys those
  deployments right after a release, e.g. `railway redeploy`, instead of waiting
  for the platform to poll the registry. A failing hook only warns.

## 2026-11-14 — Pre-release 0.3.0-rc.2

- Adds the guides on the site (`/docs`) and the GitHub links to rc.1. Published
  only as `neecat/pulse:0.3.0-rc.2`; `latest` stays on 0.2.6 until the
  assistants are confirmed on a real cluster.

## 2026-11-14 — Self-hosting guide on the site (`feat/self-hosting-guide`)

- `docs/deployment.md` is now a full self-hosting guide: requirements, a local
  try-out, a setup comparison, container platforms (Railway, Render, Fly.io),
  first sign-in, a configuration reference, upgrades and troubleshooting.
- The site publishes it at `/docs/self-hosting` (and the assistant guide at
  `/docs/assistants`), with a sidebar and section links, from the same Markdown.
  Laid out like openGym's docs: the contents follow the section you're reading,
  and phones get a floating **Contents** button.
- The landing page gets a "Run Pulse on your own server" section, feature cards
  link to the matching guide section, and the header (**Docs**, **GitHub**) and
  footer link to the guides and the repository.

## 2026-11-12 — Pre-release 0.3.0-rc.1

- Claude Code and Codex on linked clusters, session security and assistant
  robustness (see below). Published only as `neecat/pulse:0.3.0-rc.1` to test
  on a real deployment; `latest` stays on 0.2.6.

## 2026-11-11 — Assistant robustness (`fix/session-security`)

- The assistant watchdog logs a failed check and keeps running, so revocation,
  idle timeouts and approval expiry stay enforced after a transient DB error.
- Codex streams send only the messages changed since the previous update
  (`AssistantLive.partial`); the app merges them into what it already has.
- Connecting Codex or Claude locks only that account; a shared lock just
  reserves capacity, so a slow cluster no longer blocks other users.
- The Claude history reader keeps the newest project directories and
  transcripts instead of the first ones the filesystem returns.

## 2026-11-08 — Session security (`fix/session-security`)

- Require recent authentication when adding or deleting passkeys, including at
  registration verification. Reuse inline password/passkey confirmation in the
  settings and passkey hint, and retry the requested change after confirmation.
- Share password-guessing limits across login, password confirmation and password
  changes, so changing endpoints cannot bypass a lockout.
- Bind Codex and Claude access to the confirmed browser that connected them;
  another session cannot read transcripts, setup links or approvals, send prompts,
  approve commands or stop its connection without explicitly connecting itself.
- Revalidate live streams before sending updates and on idle keepalives. Logout,
  session revocation, password changes and expiry close the original stream.
- Use session token hashes for grants, challenges and stream identity, so reused
  SQLite session ids cannot inherit access. No schema changes or new dependencies.
- Add regression coverage for the reported attacks, cross-endpoint lockouts,
  browser isolation, revocation/expiry and reused ids, plus inline passkey UI flows.
- Validation: 264 backend tests and 81 frontend tests pass; lint, formatting,
  backend/frontend type checks and the production web build pass.

## 2026-11-07 — Claude Code and Codex cluster conversations (`feat/remote-assistants`)

- **Assistants** opens a native chat UI backed by `codex app-server` on an owned,
  direct SSH account. Reuses Pulse's per-user keys, host pins and jump hosts;
  no new services, runtime dependencies or browser requests to AI APIs.
- Existing cluster-local Codex conversations can be browsed and resumed. New
  chats use an absolute project directory. Replies and tool output stream over
  SSE; background turns keep running when the phone closes.
- Uses the cluster's existing Codex sign-in or its official ChatGPT device-code
  flow, launched from the UI. No API keys or copied provider tokens.
- Command/file approval cards, user questions, interrupt and disconnect controls;
  untrusted command approvals, workspace sandbox and user review on resumed
  threads. Session/action audit for owners and admins, without transcript content.
- Off by default (`PULSE_ASSISTANTS_ENABLED`); real direct accounts only. Password
  or session-bound, single-use passkey reauthentication; bounded RPC/state memory,
  fail-closed unsupported requests, expiry of approvals, revocation/idle watchdog.
- **Claude Code fallback:** native `claude auth login` with a provider link and
  optional one-time code, followed by official Remote Control. Recent local
  Claude conversations can be selected in Pulse; its unmodified CLI resumes
  them on the cluster and **Open in Claude** hands off to Claude's own mobile/web
  UI for prompts and approvals. No SDK subscription login or token copying.
- Native project-trust/Remote Control confirmations are explicit, provider URLs
  are allowlisted, and setup output stops being retained once connected. A
  stdlib-only helper reads bounded local transcript metadata, never credentials.
- Tests cover real local SSH with a scripted app-server (no inference or real
  jobs): sign-in, existing history, explicit resume, pending sbatch approval,
  audit, disconnect, user/guest/agent isolation, paths and passkey confirmation.
- Validation: 245 backend tests and 78 frontend tests; lint/types clean, production
  web build passes. Browser checked on a phone-sized and desktop viewport with
  simulated sign-in, history/resume, explicit sbatch approval and reload recovery;
  both provider flows have no horizontal scroll or JavaScript errors. Claude
  native sign-in, code forwarding, explicit trust and handoff also pass at
  320/390 px, with reload recovery and dark-mode checks. No real inference or
  cluster job was started during validation.

## 2026-11-06 — Release 0.2.6

- Site stats for admins (see below).

## 2026-11-06 — Site stats for admins (`feat/site-stats`)

- Settings → **Site · last 7 days**, for admins: visitors and page views,
  demos started (and how many are running), sign-ups (and how many came from an
  address that tried the demo that day), active users of all accounts, and a
  30-day bar chart of visitors.
- Counted on the server with no cookies and no third parties: a view is a
  signed-out load of the landing or sign-in page; one row per day and counter
  in `daily_counts`; distinct visitors via a salted hash that's rotated daily
  and kept only in memory. `GET /api/stats` is admin-only (others get 404).
- Tests: 5 backend (counting, a new day, only totals stored, signed-in use
  isn't a visit, admin-only), 2 frontend (weekly totals). Checked in a browser
  on desktop and a phone.

## 2026-11-06 — Release 0.2.5

- Pre-public hardening (see below): no public API map or server banner, an
  image without pip and setuptools, one patched Vite. The roadmap is easier to
  scan and plans a Claude and Codex integration. On GitHub: private
  vulnerability reporting, secret scanning, push protection and Dependabot
  alerts and security updates are on.

## 2026-11-06 — Check before going public (`chore/pre-public-check`)

- **Secrets:** gitleaks over all 106 commits on every branch: none. No `.env`,
  key, database or data file was ever committed.
- **Dependencies:** pip-audit (66 Python packages) clean. Trivy on the frontend
  lockfile: shipped packages clean; the dev server's Vite 8.1.5 (a nested copy
  under Vitest) had a command-injection advisory, so `overrides` pins one
  Vite 8.1.6. minimatch (dev-only, medium, needs a major version) remains.
- **Image:** Trivy found setuptools 70.3.0 (HIGH, CVE-2025-47273), which turned
  out to be pip's bundled copy; the image now ships without pip and setuptools.
  Python packages are clean; Debian base packages have nothing fixable yet (the
  build already applies every published update).
- **App:** `/docs`, `/redoc` and `/openapi.json` were public; now off (test
  added). The `server: uvicorn` banner is gone. Re-checked: signed-out
  requests get 401, cross-site POSTs 403, oversized bodies 413, strict CSP and
  frame/type headers, HSTS over HTTPS, the process runs as `pulse` with a
  private `/data`. Bandit: one medium, a false positive (the agent only
  accepts http(s) server addresses).
- **Repository:** MIT licence, `SECURITY.md` reporting route, CI with read-only
  permissions and no secrets.

## 2026-11-05 — Release 0.2.4

- The landing page fits phones (see below).

## 2026-11-05 — Landing page on phones (`fix/landing-mobile`)

- The hero grid sized its one phone column to the preview's longest line, so
  the page was ~450 px wide and scrolled sideways; it now fits (`grid-cols-1`).
- On phones an opened sign-in or sign-up form replaces the hero instead of
  opening below the fold (the demo banner's "Create your account" landed there).
- Buttons keep their labels on one line and share the row or stack evenly;
  preview badges size to their text; the notification's time sits at the
  right; the footer command doesn't break.
- Checked at 320, 360, 375, 390, 414, 768 and 1280 px: no sideways scroll, no
  wrapped buttons.

## 2026-11-05 — Release 0.2.3

- Public site (see below): `PULSE_DEMO` landing page and demo guests on
  simulated clusters, passkey-first sign-up, and the security hardening for
  both.

## 2026-11-05 — Public site: landing page, demo, passkey sign-up (`feat/public-site`)

- `PULSE_DEMO=true` makes a server a public site. Signed-out visitors see a
  landing page (hero, a still of the jobs list drawn with the app's own
  components, features) with **Try the demo**, **Create your account** and
  **Sign in**.
- **Demo guests:** one click signs into a temporary account with simulated LUMI
  and Leonardo clusters whose story starts at that moment, so jobs start, fail
  and diverge within minutes, and the activity feed is filled from the first
  poll. A banner counts down to deletion (24 h) and leads to sign-up. Guests are
  rate-limited (30 per address per hour), capped at 1,000 alive (the oldest make
  way), and can't set a password or add passkeys.
- **Real and simulated side by side:** `slurm.WithSimulated` sends guests'
  accounts to the simulated cluster and everyone else's over SSH. Any account a
  guest adds is simulated too, so the demo can't be used to reach other hosts.
- **Passkey-first sign-up:** a username and a passkey, no password and no email.
  The account exists only once the passkey verifies. Settings offers a backup
  password ("Set a password", no current one needed) and nudges until there's a
  backup. "Use a password instead" remains.
- Security pass on all of the above: guests can't create teams or invite links
  (which would mint real accounts with sign-ups off), use the agent, or add
  more than 5 clusters; simulated accounts never go over SSH and guests still
  expire after `PULSE_DEMO` is switched off; demo clusters are polled only
  while watched; guests and sign-ups have total limits besides per-address
  ones (forged `X-Forwarded-For`); a first password on a passkey-only account
  needs a sign-in from the last 10 minutes; sign-up races answer 409, not 500.
  Each fix has a test that fails without it.
- Tests: 8 new (guest sandbox and routing, real accounts still reach SSH,
  guests isolated from each other, expiry, guest cap, passkey-only sign-up and
  backup password, sign-up switch, no password login without a password). End
  to end in a browser on an SSH-mode server: landing, demo, banner, sign-up with
  a virtual passkey, settings.

## 2026-11-05 — No automatic image builds (`ci/remove-image-workflow`)

- Removed `.github/workflows/image.yml`: images are published only with
  `make release`, to Docker Hub. No more GHCR mirror or `:edge` tag.

## 2026-11-05 — Release 0.2.2

- Jobs that run until their time limit are no longer reported as failed (see
  below).

## 2026-11-05 — Time limits aren't failures (`fix/timeout-not-failed`)

- A job that runs until its time limit (Slurm `TIMEOUT`) was reported as
  failed: red badge, "Job failed" alert and activity, counted in "Failed ·
  24h". Training for a fixed time and keeping the best checkpoint is a normal
  way to work, so it now has its own event (`job_timed_out`, "Reached time
  limit", alert on by default), a neutral "TIME LIMIT" badge, and isn't counted
  as failed. Past events are relabelled on startup.

## 2026-11-05 — Release 0.2.1

- Team sharing polish (see below): "Share all my jobs" per team, instant
  updates when sharing changes, cluster logins hidden from teammates, in-app
  confirm dialogs and a tidier create-team row.

## 2026-11-05 — Team sharing polish (`feat/team-sharing-polish`)

- "Share all my jobs" per team (Settings → Team): every account a member has,
  and any added later, without flipping switches per account. Account and job
  switches show such teams as on and locked.
- Sharing changes reach teammates' open apps at once (an `access` message on
  `/api/stream`) instead of at the next poll.
- Teammates never see the owner's cluster login: labels read "alice · LUMI",
  push titles too, and `/home/<login>/` path segments in logs, file paths and
  hyperparameters become `/home/…/`.
- In-app confirm dialogs (`useConfirm`, a native `<dialog>`) replace every
  browser `confirm()` popup; the create-team card is one tidy row.
- Tests: share-all (incl. accounts added later), access messages, path
  scrubbing; checked end to end in a browser with an owner and a member.

## 2026-11-05 — No deploy branches (`docs/drop-deploy-branches`)

- Removed the `deploy/railway` branch: Railway now runs the published
  `neecat/pulse` image, configured with `PULSE_*` variables (behind Railway's
  proxy that includes `PULSE_TRUSTED_PROXIES=*`).

## 2026-11-05 — Release 0.2.0

- Teams (see below): invite links, sharing accounts or single jobs with a team,
  live read-only views and opt-in alerts for teammates, with a security pass on
  what teammates can see.

## 2026-11-05 — Teams (`feat/teams`)

- An owner creates a team and invites members with single-use links (7 days,
  hashed; joining works with sign-ups off, rate-limited like sign-ups). Any
  member shares their own accounts with a team, or just single jobs. Members
  see what's shared (jobs, runs, metrics, activity) live and read-only, with
  opt-in push alerts ("alice · jdoe@LUMI").
- Visibility lives in `services.teams` (`visible_jobs`, `visible_events`,
  `visible_account_ids`); writes stay owner-only. Poll results carry each
  account's viewers for live updates and the polling interval; teammates who see
  only some of an account's jobs get only those jobs' events and alerts.
- UI: Settings → Team (create, invite link, members, unused links, leave,
  alerts), a switch per team on each of your accounts and jobs, a "Shared with
  you" list on Accounts, `/join/<token>` (works signed out), read-only notes on
  teammates' jobs.
- Tests: 13 backend tests (visibility, read-only, access ending on unshare,
  removal, leaving and team deletion, strangers, invite misuse, live updates,
  opt-in alerts, single-job sharing and its live updates). End to end in a
  browser: owner and a phone-sized member.

## 2026-11-05 — Releasing without CI (`feat/local-release`)

- `make release VERSION=x.y.z [NOTES=file]` publishes from a maintainer's
  machine. It checks for a clean, up-to-date `main` with the version bumped,
  runs `make check`, then builds and pushes the multi-arch image, and only
  after that pushes the tag and creates the GitHub release. Pre-releases skip
  `latest`. `DRY_RUN=1` prints the steps. Checked with ShellCheck and dry runs
  in a throwaway clone.

## 2026-11-05 — Roadmap (`docs/roadmap`)

- `ROADMAP.md` lists planned features: job actions, an in-app terminal, job
  submission, queue estimates, cluster and quota status, a full log viewer,
  more alert channels, teams and a Prometheus export. Features that act on a
  cluster share ground rules: admin opt-in, the user's own key, confirmation
  and an activity log, direct connections only.
- v0.1.4 was built and pushed from a laptop because GitHub Actions is blocked
  by an account billing lock; GitHub Releases v0.1.0–v0.1.4 were created by hand.

## 2026-11-05 — Release 0.1.4

- Security hardening before going public (see below): per-user SSH keys,
  request size limits, outgoing-connection limits, bounded memory, option
  injection and agent fixes, updated image packages.

## 2026-11-05 — Security review before going public (`fix/security-hardening`)

Scans: gitleaks over every branch (no secrets, no keys or databases ever
committed), pip-audit (clean), bandit (no real issues), Trivy on the frontend
packages (Vite dev-server CVEs) and on the image (Debian base only; pip and
setuptools updated). Manual review of auth, sessions, passkeys, CSRF, access
control, SSH commands, the agent, file parsers and outgoing connections.

Fixed:

- **Shared SSH key (high, multi-user).** Any user could add another user's
  cluster login and read their jobs. Each user now has their own key; the first
  account keeps the original one.
- **Unbounded request bodies (high).** Anyone could make the server buffer a
  huge body. 1 MB limit (16 MB for agent reports); the agent keeps reports
  under 12 MB.
- **SSRF via push endpoints and account hosts (medium).** Push only to the
  browsers' push services, without redirects. Non-admins can only connect to
  public addresses, resolved once and connected to by address.
- **Option injection (medium).** A cluster path starting with `-` reached
  `find`/`tail` as an option. Paths must be absolute; job ids are quoted.
- **Unbounded memory (medium).** The login limiter and passkey challenges
  grew without limit. Both are bounded; sign-ups are limited per address, and
  wrong setup codes count toward the address's login limit.
- **Caches keyed by job id (medium).** Node usage and metric-file listings
  mixed up jobs with the same id on different clusters or users.
- **Smaller fixes:** self-referencing YAML no longer recurses forever; the dev
  origin isn't trusted in production; the agent skips symlinks and requires an
  http(s) server; notification clicks stay on Pulse; the data directory is
  mode 700; the image installs Debian updates; Vite 8.1.6; made-up names
  replace a real cluster login in the tests.

`SECURITY.md` now documents the security model and its known limits.

## 2026-11-05 — Release 0.1.3

- Fixes direct SSH (and jump hosts) failing from the Docker image with
  `Permission denied: '/root/.ssh/crt'`.

## 2026-11-05 — Direct SSH from the Docker image (`fix/ssh-ambient-config`)

- Every direct connection from the image failed with `Permission denied:
'/root/.ssh/crt'`: the entrypoint dropped to the pulse user but kept
  `HOME=/root`, and asyncssh reads `~/.ssh` defaults (X.509 certs, config,
  agent). Tests run with a readable home, so they never saw it.
- The entrypoint now sets `HOME=/home/pulse`, and `asyncssh.connect` gets
  `config=None`, `agent_path=None` and no X.509 paths: Pulse uses only its own
  key and host-key pins, whatever environment it runs in.
- Tests: an unreadable `HOME` (the container's case) and a hostile
  `~/.ssh/config` plus `SSH_AUTH_SOCK`; both failed before the fix.

## 2026-11-05 — Release 0.1.2

- Push notifications without setup (generated VAPID keys), sturdier push
  delivery, and the README banner and support links.

## 2026-11-05 — Push keys without setup (`feat/auto-push-keys`)

- Pulse generates its VAPID key pair on first start and keeps it in
  `data_dir/vapid.json` (mode 600), like its SSH key, so push notifications work
  without running `pulse gen-vapid`. Keys set in the environment still win;
  setting only one of the two is refused at startup.
- Push contact (`sub`) defaults to `PULSE_PUBLIC_URL`; compose now sets
  `PULSE_PUBLIC_URL=https://$PULSE_DOMAIN` unless overridden.
- `/api/push/config` returns only the public key (push is always on); the
  "server has no push keys" hint is gone.
- Delivery no longer raises on a malformed subscription (dropped) or an
  unreachable push service (logged, kept), which could otherwise surface as
  an error on the cluster account being polled.

## 2026-11-04 — Release 0.1.1

- Fixes v0.1.0 failing on databases created before jump hosts (in-place column
  upgrade, see below). New README with screenshots.

## 2026-11-04 — Upgrade old databases in place (`fix/schema-upgrade`)

- v0.1.0 failed on databases created before jump hosts (`no such column:
accounts.jump_host`): `create_all` creates tables but never adds columns.
  Startup now adds missing columns and fills existing rows with each column's
  default (scalar or callable, JSON included). Additive changes only; anything
  else still needs a real migration.
- Test: an old-schema database is upgraded, keeps its rows, and a second start
  is a no-op. Also checked against a copy of a real pre-jump-host database.

## 2026-11-04 — Docker Hub and license (`feat/docker-hub`)

- Images publish to Docker Hub as `neecat/pulse` (GHCR kept as a mirror):
  version tags plus `latest` for releases (`git tag v1.2.3`), `edge` for every
  push to `main`; pre-release tags never become `latest`. The Docker Hub
  description is synced from the README. Docker Hub is skipped until the
  `DOCKERHUB_TOKEN` secret exists, so forks and PRs don't fail.
- MIT license (`LICENSE`, image labels, package metadata).
- Release steps in `CONTRIBUTING.md`.

## 2026-11-04 — Jump hosts (`feat/jump-hosts`)

- Direct accounts can go through a jump host (`ssh -J` / `ProxyJump`), as on
  NHR@FAU's `alex`. Paste `ssh -J gateway user@cluster`; Pulse connects to the
  gateway, tunnels to the login node, reuses both connections and pins both host
  keys. Errors say which hop failed.
- This is the reliable option for clusters without cron, where the agent
  can't keep running: nothing stays on the cluster.
- Agent: errors now go to `~/.config/pulse-agent/agent.log` (rotated at 64 KB),
  since cron discards output; the stale-agent message explains the no-cron case.
- Tested against two in-process SSH servers (a forwarding jump host and a fake
  cluster): tunnel used, connections reused, jump host key pinned, unreachable
  jump host named in the error.

## 2026-11-04 — Platform-neutral main (`chore/remove-railway`)

- `main` stays generic for open-source self-hosting. Railway-specific setup
  (`railway.json`, no `VOLUME` in the Dockerfile, the Railway guide) lives on
  the `deploy/railway` branch, which Railway builds from and which merges in
  `main` to pick up changes.
- Kept on `main` because they're generic: listening on a platform's `PORT`, and
  the entrypoint taking ownership of root-owned volumes and bind mounts.

## 2026-11-04 — Passkeys (`feat/passkeys`)

- Sign in with a passkey (Face ID, Touch ID, Windows Hello, security keys) as
  well as a password. The sign-in screen has a passkey button, and the
  username field offers saved passkeys through browser autofill (WebAuthn
  conditional mediation), so signing in is a tap. After a password sign-in, a
  one-time hint offers to add one; Settings lists and removes them.
- Server: `webauthn` library; discoverable credentials (no username needed);
  single-use challenges with a 5-minute TTL; origin and domain checked, so a
  passkey response replayed from another site is rejected; optional
  `PULSE_PUBLIC_URL` pins the domain.
- Tests: a software authenticator (`tests/softauthn.py`) drives registration
  and sign-in through real verification (phishing origin, replay, removed and
  foreign passkeys, per-user isolation). In the browser, Chrome's virtual
  authenticator ran password sign-in → add passkey → sign out → automatic
  passkey sign-in.
- Also: settings validation errors no longer echo rejected values (a
  too-short `PULSE_ADMIN_PASSWORD` used to appear in the log).

## 2026-11-04 — Railway deployment (`feat/railway`)

- `railway.json`: Dockerfile build, one replica (SQLite and in-memory live
  updates need a single instance), health check on `/api/health`.
- Pulse listens on the platform's `PORT` (Railway, Render, Fly, Heroku) unless
  `PULSE_PORT` is set. Testing caught the image's built-in `PULSE_PORT` default
  overriding it, which would have failed every Railway deploy; that default is
  removed.
- The image starts through an entrypoint that takes ownership of root-owned
  volumes (as Railway mounts them), then drops to the unprivileged `pulse` user.
- Verified by running the image as Railway would: `PORT`, a root-owned `/data`,
  proxied HTTPS giving `Secure` cookies and HSTS.
- Guide: `docs/deployment.md` → Railway.

## 2026-11-04 — Self-hosting: image, HTTPS, CI (`feat/deployment`)

- **Container image:** a multi-stage `Dockerfile` (Bun installs and Node builds
  the web app; slim Python runtime, non-root, `/data` volume, health check).
  257 MB, runs in about 70 MB of RAM. Verified locally: setup code in the logs,
  sign-in, live stream, security headers, data and sessions surviving a
  restart, healthy status.
- **HTTPS:** `compose.yaml` runs Pulse behind Caddy with automatic Let's Encrypt
  certificates; only Caddy is exposed. `docs/deployment.md` also covers
  Tailscale (private HTTPS, no domain), running without Docker (systemd
  unit), push setup, users, backups and a security checklist.
- **Hardening:** first-run setup needs a one-time code from the server log;
  short env admin passwords fail at startup; CSP and other security headers,
  HSTS over HTTPS; forwarded headers trusted only from configured proxies;
  fonts bundled (no Google Fonts), and no inline scripts.
- **CI:** checks for both packages plus an image build on every PR; multi-arch
  images (amd64, arm64) published to GHCR from `main` and `v*` tags; Dependabot.
- **Open source:** README for new users, `CONTRIBUTING.md`, `SECURITY.md`
  (private vulnerability reporting). A license is still to be chosen.

## 2026-11-04 — Authentication (`feat/auth`)

- Username/password sign-in with scrypt hashes (standard library) and revocable
  cookie sessions. The admin account comes from `PULSE_ADMIN_*` env vars or
  Docker secrets and follows them on restart; otherwise first-run setup in the
  browser.
- Sign-up off by default; login rate limiting; CSRF origin check; per-user data
  isolation tested; `pulse create-user` / `reset-password` CLI.
- UI: sign-in and setup screens; Settings → Your account (password, devices,
  sign out).

## 2026-11-04 — Analysis, phase 2 (`feat/analysis`)

- **Runs page** (`/runs`):
  - Sortable table with the primary metric, a validation metric and the
    hyperparameters that actually vary (picked automatically; a column picker
    customises them).
  - Sweep chips narrow it to one job array; select runs to compare.
  - **Parallel coordinates:** one axis per hyperparameter, log scale chosen
    automatically for values like learning rates, and the metric axis. Lines
    are coloured best to worst, and hover is synced with the table.
- **Sweeps:** job array tasks (`123_4`) group by array id. On the jobs list a
  sweep is one collapsible row with task counts by state and an "Analyse" link.
- **Metric alerts** (new event kinds, configurable in Settings):
  - NaN/Inf loss.
  - Diverging: smoothed loss more than X% above its best smoothed value, so
    noise and one-off good batches don't trigger it.
  - Plateau: no new best loss for N minutes.
  - Backed by running per-metric summaries, so no history scans.
- **Per-node usage:** one `srun` step samples CPU, memory and every GPU on
  each node at most once a minute (also for CPU-only jobs). The job page shows
  per-node CPU/memory/GPU charts and a live per-GPU grid.
- Mock cluster: a 6-task learning-rate sweep where one unstable task diverges,
  then goes NaN, about 5 and 15 minutes after startup.
- 110 backend tests, 58 frontend tests.

## 2026-11-04 — Configuration and constants (`feat/analysis`)

- Each kind of value now has one home (rule in `AGENTS.md`):
  - `pulse/constants.py` and `src/config/constants.ts` hold the shared limits
    that were scattered across about 15 modules.
  - Operator tunables (SSH command timeout and keepalive, metric discovery and
    node-stats intervals, push TTL/timeout) moved into `Settings`, so `.env`
    can override them.
  - `src/config/env.ts` is the only reader of build-time env vars.
  - New `frontend/.env.example`; `backend/.env.example` documents every setting.
- Lint guards: `os.environ`/`os.getenv` outside `Settings` (ruff TID251) and
  `import.meta.env` outside `config/env.ts` (ESLint) fail the build.
- Audit: no secrets were hardcoded. VAPID keys, database URL and SSH settings
  were already env-only, the generated SSH key lives in gitignored `data/`, and
  agent tokens are stored as hashes.
- Extracted a `useCopy` hook (copy feedback was implemented twice).

## 2026-11-04 — Training metrics, phase 1 (`feat/metrics`)

Monitoring features from TensorBoard and W&B, without users changing their
training code.

- **Collection:** TensorBoard event files (scalars, PyTorch and TF2 styles),
  `metrics*.jsonl`, `metrics*.csv`/`progress.csv` (e.g. Lightning
  CSVLogger), and `step=… loss=…` stdout lines. Hyperparameters come from
  `hparams.yaml`/`config.yaml`/`.json`, including W&B's config format.
- **Efficient:** files are discovered at most once a minute per job and then
  read incrementally by byte offset (256 KB per file per poll); points are
  deduplicated by step. It works the same over direct SSH (one command per
  job) and through the agent, which persists the server's offsets between
  cron runs.
- **UI:**
  - One chart per metric, grouped by prefix (`train/`, `val/`).
  - Smoothing slider (debiased EMA, raw line shown faint), log scale, step or
    time x-axis, and a hover/touch readout. Chart settings are remembered per
    device.
  - Hyperparameters table.
  - Notes and tags on jobs; tags show on the list and are searchable.
  - Search the jobs list by name, id, tag, partition or cluster.
  - Compare: select up to 6 jobs to overlay their curves and diff their
    hyperparameters (only the differences, by default).
- Charts are a dependency-free SVG component; the frontend gained no new
  runtime dependencies. The backend gained PyYAML.
- 91 backend tests (event files generated by tensorboardX, incremental SSH
  reads against a fake server, agent chunks end to end) and 51 frontend tests.

**Next (phase 2):** runs table with hyperparameter columns, parallel
coordinates, job arrays as sweeps, per-node CPU/memory/GPU timeline, and alerts
on metric values (NaN, divergence, plateau).

## 2026-11-04 — Settings (`feat/settings`)

- New **Settings** tab (replaces "Alerts"); every option applies instantly:
  - Appearance, per device: theme (System / Light / Dark), density
    (Comfortable / Compact), and event times (relative / clock).
  - Jobs list, per device: default view, finished-job history (6/24/48 h),
    and loss sparklines on or off.
  - Notifications: device push on/off/test, plus per-event toggles.
  - Monitoring, per user, server-side: refresh while open (5 s–1 min), refresh
    in the background (1–15 min), stall threshold, and time-limit warning %.
  - Connection: demo/SSH mode, Pulse's SSH key, and version.
- The poller now schedules each account by its owner's refresh settings
  (5 s tick) and uses their alert thresholds; agents follow the same pace.
- The theme applies before first paint (no flash) and follows OS changes in
  System mode.

## 2026-11-04 — Login-node agent (`feat/login-node-agent`)

- For clusters where Pulse can't sign in unattended (2FA, SSH certificates).
  When adding an account, choose **Via agent** and the app shows one command
  to paste on the login node; it switches to "Connected" when the first report
  arrives.
- `pulse_agent.py`: one file, Python 3.6+ stdlib only, no root, no daemon.
  Cron starts it every minute; each run reports for ~55 s at the pace the
  server returns (10 s while you're watching, 60 s otherwise) under a lock.
  It samples GPUs at most once a minute, and has `status`, `uninstall` and
  `loop` commands (`loop` for nodes without cron).
- Server: per-account agent token (hash stored; reissuing revokes the old one);
  reports go through the same ingest path as polling, so events, push and live
  updates are identical. Silent agents get flagged after 3 minutes.
- Verified end to end: the browser created an agent account, the copied
  command ran in a sandbox with fake Slurm binaries, and the UI flipped to
  Connected live.

**Caveats:** the cluster must be able to reach Pulse over HTTP(S), so it needs
a public address, not `localhost`. Load-balanced login aliases run cron on
whichever node you installed on.

## 2026-11-04 — Live updates and quick setup (`feat/live-updates-and-quick-setup`)

- Product principles added to `AGENTS.md`: lightweight, real-time, simple.
- **Real-time:** Server-Sent Events at `/api/stream`. The poller publishes one
  update per user per cycle and the UI refreshes in place. A change reaches
  the browser ~50 ms after a poll completes, measured locally. Polling is
  adaptive: 10 s while the app is open anywhere, 60 s otherwise, and
  immediate when the app opens. A pulsing dot in the header shows the live
  connection.
- **Efficient over SSH:** one persistent connection per account with
  keepalives; GPU sampling (which starts a job step) at most once a minute.
- **Easy setup:** add an account by pasting an SSH login (`jdoe@host`,
  `ssh -p 2222 jdoe@host`, …). Pulse generates its own ed25519 key and shows
  a copy-ready `authorized_keys` command, pins the host key on first connect,
  names the cluster from the hostname, tests the connection immediately, and
  explains failures in plain language.
- **One process:** the API can serve the built web app (`PULSE_STATIC_DIR`);
  `make start` does that. The whole app runs in ~70 MB RAM.
- The SSH client is now tested against an in-process asyncssh server that
  fakes the Slurm CLI (auth, reuse, host-key pinning, error messages).
- 55 backend and 32 frontend tests.

**Caveat:** some centres require MFA or certificate-based SSH (for example
step-ca with 2FA), which blocks unattended access with a static key. Those need
a small agent on the login node that pushes to Pulse (not built yet).

## 2026-11-04 — Frontend dashboard (`feat/frontend-dashboard`)

- Created the private GitHub repo and pushed the history; work now lands via PRs.
- Replaced the mock data with a typed API layer (`src/api`) and TanStack Query
  hooks that refresh every 15 s.
- Pages: Jobs dashboard (stats, account filter, active/all toggle, loss
  sparklines, recent activity), job detail (time used, epoch/loss/GPU stats,
  loss and GPU charts, Slurm metadata, log tail), Activity (events by day),
  Accounts (add / alerts toggle / test connection / remove), Alerts (device
  push, per-event preferences, install help).
- PWA: service worker for Web Push and notification clicks, manifest with
  192/512 icons, safe-area insets, a bottom tab bar on phones, and iOS
  home-screen detection before asking for push.
- Light and dark themes follow the system setting.
- Checked in a browser against the mock backend at 390 px and 1280 px.

**Next up:** real authentication, Alembic migrations, metric retention, offline
caching in the service worker, and trying SSH mode on a real cluster.

## 2026-11-04 — Backend API (`feat/backend-api`)

- FastAPI app (`backend/src/pulse`) with async SQLAlchemy on SQLite. Tables:
  users, accounts, jobs (latest snapshot), job_metrics (time series), events,
  push_subscriptions.
- `SlurmClient` interface with two implementations:
  - `MockSlurmClient`: deterministic simulated cluster whose jobs start, finish,
    fail (OOM), stall and near their time limit within ~10 minutes of startup.
  - `SshSlurmClient`: one SSH connection per poll; `sacct -X -P` (epoch times
    via `SLURM_TIME_FORMAT=%s`), `scontrol` for StdOut, `tail` for loss/epoch,
    `srun --overlap nvidia-smi` for GPU usage (best effort).
- Poller: polls all accounts concurrently every 30 s, upserts jobs, records
  metrics, and emits events for start / complete / fail / cancel, 90% of time
  limit, and no log output for 15 min. The first poll of an account seeds
  silently, and one-shot warnings are latched per job.
- Web Push notifier (VAPID via pywebpush) that respects per-user alert
  preferences and per-account mute, and prunes expired (404/410) subscriptions.
- REST API under `/api`: accounts CRUD + connection check, jobs list/detail,
  events, preferences, push config/subscribe/unsubscribe/test, health.
- `pulse serve` and `pulse gen-vapid` CLI commands.
- 36 tests (parsers, event rules, mock timeline, API, notifier); ruff and strict
  mypy are clean.

**Known gaps:** authentication is a single-user stub; schema is created with
`create_all` (no migrations yet); job_metrics has no retention policy.

## 2026-11-04 — Project structure (`chore/project-structure`)

- Imported the Lovable prototype as the baseline commit.
- Moved the web app into `frontend/`; reserved `backend/` for the API.
- Removed every Lovable dependency: `@lovable.dev/vite-tanstack-config`,
  `.lovable/`, the Lovable error-reporting hooks, and the bunfig exemptions.
- Switched from TanStack Start (SSR + Nitro) to a client-side Vite SPA with
  TanStack Router file routes. The app is a PWA backed by a separate API, so
  SSR added a server runtime without a benefit.
- Removed ~45 unused shadcn/Radix components and their dependencies.
- Added `AGENTS.md` (conventions), `CLAUDE.md`, `.editorconfig`, and a combined
  `.gitignore` for Node and Python.
