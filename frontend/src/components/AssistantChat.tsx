import { memo, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "@tanstack/react-router";
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Square, X } from "lucide-react";
import { api } from "@/api/client";
import type {
  AssistantApproval,
  AssistantChoice,
  AssistantDecision,
  AssistantLive,
  AssistantMessage,
  AssistantMode,
  AssistantModel,
  AssistantProvider,
} from "@/api/types";
import { Button } from "@/components/Button";
import { Markdown } from "@/components/Markdown";
import { ASSISTANT_MAX_INPUT } from "@/config/constants";
import { useAssistantAction, useAssistantHistory, useAssistantModels } from "@/hooks/use-assistant";
import { useFullScreen } from "@/hooks/use-full-screen";
import { useStickToBottom } from "@/hooks/use-stick-to-bottom";
import {
  choiceToSend,
  EFFORT_LABELS,
  loadChoice,
  mergeAssistantMessages,
  MODES,
  PROVIDER_NAMES,
  saveChoice,
  toolSummary,
} from "@/lib/assistant";
import { parseMarkdown } from "@/lib/markdown";
import { cn } from "@/lib/utils";

export function AssistantChat({
  account,
  provider,
  id,
  live,
  onClose,
}: {
  account: number;
  provider: AssistantProvider;
  id: string;
  live: AssistantLive;
  /** Back to the conversation list (phones, where the chat fills the screen). */
  onClose: () => void;
}) {
  const name = PROVIDER_NAMES[provider];
  const history = useAssistantHistory(account, provider, id, true);
  const resume = useAssistantAction(account, () => api.assistants.resume(account, provider, id));
  const opened = live.opened.includes(id);
  const models = useAssistantModels(account, provider, opened);
  const [choice, setChoice] = useState<AssistantChoice>(() => loadChoice(provider));
  const choose = (next: AssistantChoice) => {
    setChoice(next);
    saveChoice(provider, next);
  };
  const send = useAssistantAction(account, (prompt: string) =>
    api.assistants.turn(account, provider, id, prompt, choiceToSend(choice, models.data)),
  );
  const interrupt = useAssistantAction(account, () =>
    api.assistants.interrupt(account, provider, id),
  );
  const [draft, setDraft] = useState("");
  // A prompt sent while a turn runs waits here and goes out when the turn ends.
  const [queued, setQueued] = useState<string | null>(null);
  const messages = mergeAssistantMessages(history.data?.messages ?? [], live.messages[id] ?? []);
  const working = id in live.active;
  const error = history.error ?? resume.error ?? send.error ?? interrupt.error;
  const approvals = live.approvals.filter((item) => item.thread_id === id);
  // Changes whenever something new appears, including text streaming into a message.
  const growth = `${messages.length}:${messages.reduce((n, m) => n + m.text.length, 0)}:${working}:${approvals.length}`;
  const scroller = useStickToBottom<HTMLDivElement>(growth);
  const form = useRef<HTMLFormElement>(null);
  const screen = useFullScreen();
  const section = useRef<HTMLElement>(null);
  const submit = (prompt: string) =>
    send.mutate(prompt, {
      onSuccess: () => scroller.follow(),
      // Not sent: give the text back rather than lose it.
      onError: () => setDraft((current) => current || prompt),
    });
  const latestSubmit = useRef(submit);
  latestSubmit.current = submit;
  // The waiting prompt goes out as soon as the turn ends.
  useEffect(() => {
    if (queued !== null && !working && opened) {
      setQueued(null);
      latestSubmit.current(queued);
    }
  }, [queued, working, opened]);
  useEffect(() => {
    // Beside the list, bring the whole chat (and its composer) into view.
    if (window.matchMedia("(min-width: 1024px)").matches)
      section.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, []);
  return (
    <section
      ref={section}
      aria-label={`${name} conversation`}
      style={screen}
      // Phones: fills the visible screen above the keyboard, like a chat app.
      // Wider screens: a card beside the conversation list.
      className="fixed inset-x-0 top-(--vv-top) z-30 flex h-(--vv-height) min-w-0 flex-col bg-background lg:static lg:z-auto lg:h-[75dvh] lg:rounded-lg lg:border lg:bg-surface"
    >
      <header className="pt-safe shrink-0 border-b lg:pt-0">
        <div className="flex items-center gap-2 px-2 py-2 lg:px-4 lg:py-3">
          <button
            type="button"
            aria-label="Back to conversations"
            onClick={onClose}
            className="flex size-9 shrink-0 items-center justify-center rounded-md hover:bg-muted lg:hidden"
          >
            <ChevronLeft className="size-5" />
          </button>
          <div className="min-w-0 flex-1">
            <h3 className="truncate text-sm font-medium">
              {history.data?.thread.title ?? "Conversation"}
            </h3>
            <p className="truncate font-mono text-xs text-muted-foreground">
              {history.data?.thread.work_dir}
            </p>
          </div>
          <Link to="/" className="shrink-0 px-2 text-xs underline">
            View jobs
          </Link>
        </div>
      </header>
      <div
        ref={scroller.ref}
        onScroll={scroller.onScroll}
        className="min-h-0 flex-1 space-y-3 overflow-y-auto overscroll-contain p-4"
        aria-label="Conversation"
      >
        {messages.map((item) =>
          item.role === "tool" ? (
            <ToolStep key={item.id} item={item} />
          ) : item.role === "user" ? (
            <div key={item.id} className="flex justify-end">
              <div className="max-w-[85%] rounded-2xl bg-muted px-4 py-2.5 text-sm whitespace-pre-wrap break-words [overflow-wrap:anywhere]">
                <span className="sr-only">You: </span>
                {item.text}
              </div>
            </div>
          ) : (
            <div key={item.id}>
              <span className="sr-only">{name}</span>
              <AssistantText text={item.text} />
            </div>
          ),
        )}
        {!messages.length && (
          <p className="text-sm text-muted-foreground">
            {history.isPending
              ? "Loading conversation…"
              : "Describe the training or task you want to run."}
          </p>
        )}
        {approvals.map((item) => (
          <ApprovalCard key={item.id} account={account} provider={provider} approval={item} />
        ))}
        {working && (
          <p role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
            <span className="size-2 animate-pulse rounded-full bg-run" />
            {approvals.length
              ? "Waiting for your response"
              : `${name} is working… You can close Pulse and return here.`}
          </p>
        )}
      </div>
      <div className="pb-safe shrink-0 border-t lg:pb-0">
        <div className="space-y-2 p-3 lg:p-4">
          {approvals.length > 0 && !scroller.atBottom && (
            <button
              type="button"
              onClick={scroller.follow}
              className="flex w-full items-center justify-center gap-1.5 rounded-md bg-pend/10 px-3 py-1.5 text-xs text-foreground"
            >
              {name} is waiting for your approval
              <ArrowDown className="size-3.5" />
            </button>
          )}
          {queued !== null && (
            <div className="flex items-center gap-2 rounded-md bg-muted px-3 py-1.5 text-xs">
              <span className="shrink-0 text-muted-foreground">Sends when {name} finishes:</span>
              <span className="min-w-0 flex-1 truncate">{queued}</span>
              <button
                type="button"
                aria-label="Don't send"
                onClick={() => {
                  setDraft((current) => (current ? `${queued}\n${current}` : queued));
                  setQueued(null);
                }}
                className="shrink-0 rounded p-0.5 text-muted-foreground hover:text-foreground"
              >
                <X className="size-3.5" />
              </button>
            </div>
          )}
          {error && (
            <p role="alert" className="text-sm text-fail">
              {error instanceof Error ? error.message : "Couldn't complete that request."}
            </p>
          )}
          {!opened ? (
            <div className="space-y-2">
              <p className="text-xs text-muted-foreground">
                Continue this cluster conversation here. {name} asks you before running commands or
                changing files, and acts as your cluster login.
              </p>
              <Button disabled={resume.isPending} onClick={() => resume.mutate()}>
                {resume.isPending ? "Opening…" : "Continue this conversation"}
              </Button>
            </div>
          ) : (
            <form
              ref={form}
              className="rounded-2xl border bg-background p-2 focus-within:ring-1 focus-within:ring-ring"
              onSubmit={(event) => {
                event.preventDefault();
                if (!draft.trim() || send.isPending) return;
                setDraft("");
                if (working) setQueued((current) => (current ? `${current}\n${draft}` : draft));
                else submit(draft);
              }}
            >
              <textarea
                aria-label="Prompt"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  // Enter sends and Shift+Enter adds a line, where there's a keyboard to do it.
                  if (
                    event.key === "Enter" &&
                    !event.shiftKey &&
                    !event.nativeEvent.isComposing &&
                    window.matchMedia("(pointer: fine)").matches
                  ) {
                    event.preventDefault();
                    form.current?.requestSubmit();
                  }
                }}
                placeholder={working ? `${name} is working…` : "Train this model on 4 GPUs…"}
                rows={1}
                maxLength={ASSISTANT_MAX_INPUT}
                // 16px on phones: iOS zooms the page into smaller text fields.
                className="block max-h-40 w-full resize-none bg-transparent px-2 py-1.5 text-base outline-none field-sizing-content lg:text-sm"
              />
              <div className="flex items-center gap-1">
                <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
                  <select
                    aria-label="Permissions"
                    title={MODES.find((m) => m.id === (choice.mode ?? "ask"))?.hint}
                    className={cn(PICKER, choice.mode === "auto" && "text-pend")}
                    value={choice.mode ?? "ask"}
                    disabled={working}
                    onChange={(event) =>
                      choose({ ...choice, mode: event.target.value as AssistantMode })
                    }
                  >
                    {MODES.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                  {models.data && (
                    <ChoicePicker
                      models={models.data}
                      choice={choice}
                      disabled={working}
                      onChange={(next) =>
                        choose({ ...next, ...(choice.mode ? { mode: choice.mode } : {}) })
                      }
                    />
                  )}
                </div>
                {working && (
                  <button
                    type="button"
                    aria-label="Stop"
                    title={`Stop ${name}`}
                    disabled={interrupt.isPending}
                    onClick={() => {
                      // Stopping means rethinking: a waiting prompt goes back to the box.
                      if (queued !== null) {
                        setDraft((current) => (current ? `${queued}\n${current}` : queued));
                        setQueued(null);
                      }
                      interrupt.mutate();
                    }}
                    className={ROUND}
                  >
                    <Square className="size-3.5 fill-current" />
                  </button>
                )}
                {(!working || draft.trim()) && (
                  <button
                    type="submit"
                    aria-label="Send"
                    title={working ? `Send when ${name} finishes` : undefined}
                    disabled={send.isPending || !draft.trim()}
                    className={ROUND}
                  >
                    <ArrowUp className="size-4" />
                  </button>
                )}
              </div>
            </form>
          )}
        </div>
      </div>
    </section>
  );
}

const ROUND =
  "flex size-8 shrink-0 items-center justify-center rounded-full bg-foreground text-background transition-colors hover:bg-foreground/90 disabled:opacity-40";

const PICKER =
  "h-8 min-w-0 max-w-44 truncate rounded-md bg-transparent px-2 text-xs text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50";

/** Model and thinking level for the next prompt, like Claude's own picker. */
function ChoicePicker({
  models,
  choice,
  disabled,
  onChange,
}: {
  models: AssistantModel[];
  choice: AssistantChoice;
  disabled: boolean;
  onChange: (choice: AssistantChoice) => void;
}) {
  const model =
    models.find((m) => m.id === choice.model) ?? models.find((m) => m.is_default) ?? models[0];
  if (!model) return null;
  const effort = choice.effort && model.efforts.includes(choice.effort) ? choice.effort : "";
  return (
    <div className="flex min-w-0 items-center gap-1">
      <select
        aria-label="Model"
        title={model.description}
        className={PICKER}
        value={model.id}
        disabled={disabled}
        onChange={(event) => {
          const next = models.find((m) => m.id === event.target.value);
          // Keep the thinking level when the new model supports it.
          onChange({
            model: event.target.value,
            ...(effort && next?.efforts.includes(effort) ? { effort } : {}),
          });
        }}
      >
        {models.map((m) => (
          <option key={m.id} value={m.id}>
            {m.name}
          </option>
        ))}
      </select>
      {model.efforts.length > 0 && (
        <select
          aria-label="Thinking"
          className={PICKER}
          value={effort}
          disabled={disabled}
          onChange={(event) =>
            onChange({
              model: model.id,
              ...(event.target.value ? { effort: event.target.value } : {}),
            })
          }
        >
          <option value="">
            Thinking:{" "}
            {model.default_effort
              ? `default (${EFFORT_LABELS[model.default_effort] ?? model.default_effort})`
              : "default"}
          </option>
          {model.efforts.map((level) => (
            <option key={level} value={level}>
              Thinking: {EFFORT_LABELS[level] ?? level}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}

/** Claude's reply, formatted. Memoized: replies re-render on every streamed word. */
const AssistantText = memo(function AssistantText({ text }: { text: string }) {
  const blocks = useMemo(() => parseMarkdown(text), [text]);
  return (
    <div className="text-sm break-words [overflow-wrap:anywhere]">
      <Markdown blocks={blocks} variant="chat" />
    </div>
  );
});

const STATUS_DOT: Record<string, string> = {
  inProgress: "animate-pulse bg-run",
  failed: "bg-fail",
  declined: "bg-fail",
};

/** A command, edit or other tool step: one line, with its output on demand. */
function ToolStep({ item }: { item: AssistantMessage }) {
  const { label, preview } = toolSummary(item);
  return (
    <details className="group text-xs">
      <summary className="flex cursor-pointer list-none items-center gap-2 py-0.5 text-muted-foreground hover:text-foreground [&::-webkit-details-marker]:hidden">
        <span
          className={cn(
            "size-1.5 shrink-0 rounded-full",
            STATUS_DOT[item.status ?? ""] ?? "bg-muted-foreground/50",
          )}
        />
        <span className="font-medium text-foreground">{label}</span>
        <span className="min-w-0 truncate font-mono">{preview}</span>
        {item.status && item.status !== "completed" && (
          <span className="shrink-0">{item.status === "inProgress" ? "running" : item.status}</span>
        )}
        <ChevronRight className="ml-auto size-3.5 shrink-0 transition-transform group-open:rotate-90" />
      </summary>
      <pre className="mt-1 max-h-64 overflow-auto rounded-md border bg-surface p-3 font-mono whitespace-pre-wrap break-words">
        {item.text}
      </pre>
    </details>
  );
}

function ApprovalCard({
  account,
  provider,
  approval,
}: {
  account: number;
  provider: AssistantProvider;
  approval: AssistantApproval;
}) {
  const [answers, setAnswers] = useState<Record<string, string[]>>({});
  const decide = useAssistantAction(account, (decision: AssistantDecision) =>
    api.assistants.decide(account, provider, approval.id, decision, answers),
  );
  return (
    <div className="space-y-3 rounded-md border p-3">
      <h4 className="text-sm font-medium">{approval.title}</h4>
      {approval.kind === "plan" ? (
        <div className="max-h-96 overflow-auto rounded bg-muted p-3">
          <AssistantText text={approval.detail} />
        </div>
      ) : (
        approval.kind !== "question" && (
          <pre className="max-h-72 overflow-auto rounded bg-muted p-3 font-mono text-xs whitespace-pre-wrap break-words">
            {approval.detail}
          </pre>
        )
      )}
      {approval.questions.map((question) => (
        <label key={question.id} className="block space-y-2 text-sm">
          {question.question}
          {question.options?.length ? (
            <select
              aria-label={question.question}
              className="block w-full rounded-md border bg-background px-3 py-2 text-sm"
              value={answers[question.id]?.[0] ?? ""}
              onChange={(event) => setAnswers({ ...answers, [question.id]: [event.target.value] })}
            >
              <option value="" disabled>
                Choose an answer
              </option>
              {question.options.map((option) => (
                <option key={option.label} value={option.label}>
                  {option.label} — {option.description}
                </option>
              ))}
            </select>
          ) : (
            <input
              aria-label={question.question}
              maxLength={2000}
              value={answers[question.id]?.[0] ?? ""}
              onChange={(event) => setAnswers({ ...answers, [question.id]: [event.target.value] })}
              className="block w-full rounded-md border bg-background px-3 py-2"
            />
          )}
        </label>
      ))}
      <div className="flex flex-wrap gap-2">
        <Button
          disabled={
            decide.isPending ||
            (approval.kind === "question" && approval.questions.some((q) => !answers[q.id]?.[0]))
          }
          onClick={() => decide.mutate("accept")}
        >
          {approval.kind === "question"
            ? "Answer"
            : approval.kind === "plan"
              ? "Approve plan"
              : "Approve once"}
        </Button>
        {approval.can_always && (
          <Button
            variant="ghost"
            disabled={decide.isPending}
            title="Approve, and stop asking about requests like this one"
            onClick={() => decide.mutate("always")}
          >
            Always allow
          </Button>
        )}
        <Button
          variant="ghost"
          disabled={decide.isPending}
          onClick={() => decide.mutate("decline")}
        >
          Decline
        </Button>
      </div>
      {decide.error && (
        <p role="alert" className="text-sm text-fail">
          {decide.error.message}
        </p>
      )}
    </div>
  );
}
