// Mirrors backend/src/pulse/schemas.py. Keep both in sync.

export type JobState = "PENDING" | "RUNNING" | "COMPLETED" | "FAILED" | "CANCELLED" | "TIMEOUT";

export type EventKind =
  | "job_started"
  | "job_completed"
  | "job_failed"
  | "job_cancelled"
  | "job_timed_out"
  | "job_time_limit"
  | "job_stalled"
  | "job_nan"
  | "job_diverging"
  | "job_plateau"
  | "job_overrun"
  | "job_idle_gpu";

/** "direct": Pulse polls over SSH. "agent": a script on the login node reports in. */
export type Connection = "direct" | "agent";

export interface Account {
  id: number;
  cluster: string;
  username: string;
  host: string;
  port: number;
  color: number;
  notify: boolean;
  connection: Connection;
  /** Jump host in front of the login node (ssh -J), if any. */
  jump_host: string | null;
  jump_port: number;
  jump_username: string | null;
  last_polled_at: string | null;
  last_error: string | null;
  /** Teams you share it with, read-only (your own accounts only). */
  shared_with: number[];
  /** Owner's username when a teammate shares it with you; null for your own accounts. */
  owner: string | null;
}

export interface AccountCreate {
  /** Omit to let the server derive it from the host. */
  cluster?: string;
  username: string;
  host: string;
  port?: number;
  notify?: boolean;
  connection?: Connection;
  jump_host?: string;
  jump_port?: number;
  jump_username?: string;
}

export type AccountUpdate = Partial<Pick<Account, "cluster" | "notify">>;

export interface AccountCheck {
  ok: boolean;
  error: string | null;
}

export interface Job {
  id: number;
  account_id: number;
  slurm_id: string;
  name: string;
  partition: string;
  state: JobState;
  reason: string | null;
  nodes: number;
  gpus: number;
  node_list: string | null;
  submit_time: string | null;
  start_time: string | null;
  end_time: string | null;
  time_limit_s: number | null;
  elapsed_s: number;
  exit_code: number | null;
  epoch: string | null;
  /** When the scheduler expects it to start; pending jobs only. */
  expected_start: string | null;
  /** Expected end of training at the pace of its epochs; running jobs only. */
  finish_at: string | null;
  /** GPUs unused for the owner's idle window; running jobs only. */
  idle_gpus: number;
  /** When the owner asked Pulse to cancel it, until it ends. */
  cancel_requested_at: string | null;
  last_loss: number | null;
  gpu_util: number | null;
  gpu_mem: number | null;
  loss_trend: number[];
  /** Metric shown as "Loss" and in sparklines, e.g. "loss" or "train/loss". */
  primary_metric: string | null;
  tags: string[];
  /** Job array (sweep) this task belongs to, e.g. "123" for "123_4". */
  array_id: string | null;
  time_used: number | null;
}

export interface MetricPoint {
  t: string;
  v: number;
}

export type HparamValue = string | number | boolean | null;

export interface NodeStats {
  cpu: number | null;
  mem: number | null;
  gpus: { util: number; mem: number }[];
}

export interface MetricStats {
  last: number;
  min: number;
  max: number;
}

/** A job as a row of the runs table. */
export interface Run extends Job {
  hparams: Record<string, HparamValue>;
  metric_stats: Record<string, MetricStats>;
}

export interface JobDetail extends Job {
  log_tail: string[];
  /** stderr, when the job writes it to its own file; read once it fails. */
  err_tail: string[];
  /** What a failed job's output says went wrong. */
  error: string | null;
  log_updated_at: string | null;
  note: string | null;
  hparams: Record<string, HparamValue>;
  /** Latest usage per node. */
  node_stats: Record<string, NodeStats>;
  /** System metrics: gpu_util, gpu_mem and per node sys/<node>/{cpu,mem,gpu,gpu_mem}. */
  series: Record<string, MetricPoint[]>;
  /** Teams this one job is shared with (your own jobs only). */
  shared_with: number[];
}

export interface JobUpdate {
  note?: string;
  tags?: string[];
}

/** A training-metric sample: step (if known), time, value. */
export interface StepPoint {
  s: number | null;
  t: string;
  v: number;
}

export interface JobMetrics {
  metrics: Record<string, StepPoint[]>;
  primary: string | null;
  hparams: Record<string, HparamValue>;
  files: string[];
}

export interface PulseEvent {
  id: number;
  account_id: number;
  job_id: number | null;
  kind: EventKind;
  message: string;
  created_at: string;
}

export interface Monitoring {
  live_refresh_seconds: number;
  idle_refresh_seconds: number;
  stall_minutes: number;
  time_limit_warning_percent: number;
  diverge_percent: number;
  plateau_minutes: number;
  idle_gpu_minutes: number;
}

export interface Preferences {
  alerts: Record<EventKind, boolean>;
  monitoring: Monitoring;
}

export interface PreferencesUpdate {
  alerts?: Partial<Record<EventKind, boolean>>;
  monitoring?: Partial<Monitoring>;
}

export interface Health {
  status: string;
  version: string;
  slurm_backend: "mock" | "ssh";
}

export interface SetupInfo {
  slurm_backend: "mock" | "ssh";
  /** Key users authorise on their cluster; null in demo (mock) mode. */
  ssh_public_key: string | null;
}

/** Message on the /api/stream Server-Sent Events channel. */
export type LiveUpdate =
  | { type: "update"; accounts: number[]; events: PulseEvent[] }
  /** What you may see changed (sharing, team membership): refetch everything. */
  | { type: "access" };

export interface PushConfig {
  /** VAPID key browsers subscribe with. */
  public_key: string;
}

export interface PushSubscriptionJSON {
  endpoint: string;
  keys: { p256dh: string; auth: string };
}

// Auth

export interface Me {
  id: number;
  username: string;
  is_admin: boolean;
  /** The password is set by PULSE_ADMIN_PASSWORD and can't be changed in the app. */
  password_from_env: boolean;
  /** False after a passkey-only sign-up, until a backup password is set. */
  has_password: boolean;
  /** A temporary demo account (simulated clusters, deleted after a day). */
  is_guest: boolean;
  created_at: string;
}

export interface AuthStatus {
  setup_required: boolean;
  signup_allowed: boolean;
  /** A public site: show the landing page and "Try the demo". */
  demo: boolean;
  /** Who this browser is signed in as; null when signed out. */
  user: Me | null;
}

export interface Credentials {
  username: string;
  password: string;
  /** First-run setup only: the one-time code printed in the server log. */
  setup_code?: string;
}

export interface LoginSession {
  id: number;
  user_agent: string | null;
  created_at: string;
  last_seen_at: string;
  current: boolean;
}

export interface Passkey {
  id: number;
  name: string;
  created_at: string;
  last_used_at: string | null;
}

/** WebAuthn options from the server, with the id of the pending challenge. */
export interface PasskeyOptions<T> {
  challenge_id: string;
  options: T;
}

// Teams

export interface TeamMember {
  user_id: number;
  username: string;
  joined_at: string;
}

export interface TeamInvite {
  id: number;
  created_at: string;
  expires_at: string;
}

export interface NewTeamInvite extends TeamInvite {
  /** Shown once; the link is /join/<token>. */
  token: string;
}

export interface OwnedTeam {
  id: number;
  name: string;
  members: TeamMember[];
  /** Pending invites, not yet used or expired. */
  invites: TeamInvite[];
  /** Your alerts for teammates' shared jobs. */
  alerts: boolean;
  /** All your jobs are shared with the team. */
  share_all: boolean;
}

/** A team you belong to, owned by someone else. */
export interface TeamMembership {
  team_id: number;
  name: string;
  owner: string;
  alerts: boolean;
  /** All your jobs are shared with the team. */
  share_all: boolean;
  joined_at: string;
}

export interface DayStats {
  /** YYYY-MM-DD, UTC. */
  day: string;
  /** The landing or sign-in page opened while signed out. */
  views: number;
  /** Distinct addresses among those, told apart within the day only. */
  visitors: number;
  demos: number;
  signups: number;
  /** From an address that started a demo the same day. */
  signups_after_demo: number;
}

export interface SiteStats {
  /** Oldest first. */
  days: DayStats[];
  users: number;
  active_users: number;
  guests: number;
}

export interface MembershipUpdate {
  alerts?: boolean;
  share_all?: boolean;
}

export interface TeamOverview {
  owned: OwnedTeam | null;
  memberships: TeamMembership[];
}

/** What an invite link shows before you join. */
export interface InviteInfo {
  team: string;
  owner: string;
}

/** Codex runs on the cluster; provider credentials stay with its CLI. */
export interface AssistantAccess {
  enabled: boolean;
  verified: boolean;
}
export interface AssistantConnection {
  connected: boolean;
  signed_in: boolean;
  email: string | null;
}
export interface AssistantLogin {
  url: string;
  code: string;
}
export interface AssistantThread {
  id: string;
  title: string;
  work_dir: string;
  updated_at: number;
}
export interface AssistantThreads {
  data: AssistantThread[];
  next_cursor: string | null;
}
export interface AssistantMessage {
  id: string;
  role: "user" | "assistant" | "tool";
  kind: string;
  text: string;
  status: string | null;
}
export interface AssistantConversation {
  thread: AssistantThread;
  messages: AssistantMessage[];
}
export interface AssistantQuestion {
  id: string;
  header?: string;
  question: string;
  options?: { label: string; description: string }[];
}
export interface AssistantApproval {
  id: string;
  thread_id: string;
  kind: string;
  title: string;
  detail: string;
  questions: AssistantQuestion[];
  /** Offers "Always allow": the assistant stops asking about requests like this one. */
  can_always: boolean;
}
export interface AssistantLive {
  connection: AssistantConnection;
  messages: Record<string, AssistantMessage[]>;
  active: Record<string, string>;
  opened: string[];
  approvals: AssistantApproval[];
  error: string | null;
  revision: number;
  /** Stream updates carry only the messages changed since the previous update. */
  partial: boolean;
}
export interface AssistantAudit {
  id: number;
  user_id: number;
  session_id: string;
  action: string;
  created_at: string;
}

export type AssistantProvider = "codex" | "claude";

/** A model the cluster's CLI offers, and the thinking levels it supports. */
export interface AssistantModel {
  id: string;
  name: string;
  description: string;
  efforts: string[];
  default_effort: string | null;
  is_default: boolean;
}

/** "always" also stops asking about requests like this one in the conversation. */
export type AssistantDecision = "accept" | "always" | "decline";

/** How much the assistant does without asking: ask first, accept file edits, or ask nothing. */
export type AssistantMode = "ask" | "edits" | "auto";

/** Model, thinking level and mode for a prompt; unset keeps the conversation's last choice. */
export interface AssistantChoice {
  model?: string;
  effort?: string;
  mode?: AssistantMode;
}

/** Claude Code's native sign-in on the cluster. */
export interface ClaudeState {
  connection_id: string;
  phase: "disconnected" | "sign_in" | "authorized" | "closed" | "error";
  running: boolean;
  login_url: string | null;
  setup_text: string;
  error: string | null;
}
export type ClaudeSetupAction = "enter" | "yes" | "up" | "down" | "cancel" | "code";
