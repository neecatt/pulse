import { BellRing, X } from "lucide-react";

import { useAccounts } from "@/api/queries";
import { usePush } from "@/hooks/use-push";
import { updateUiSettings, useUiSettings } from "@/lib/ui-settings";

import { Button } from "./Button";

/** Once an account is linked, offer alerts on this device where they're asked for. */
export function PushHint() {
  const { pushHintDismissed } = useUiSettings();
  const { data: accounts } = useAccounts();
  const push = usePush();

  if (pushHintDismissed || !accounts?.length) return null;
  if (push.status !== "off" && push.status !== "needs-install") return null;

  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border bg-surface px-4 py-3 text-sm">
      <BellRing className="size-4 shrink-0 text-run" />
      <span className="min-w-0 flex-1">
        {push.status === "off"
          ? "Get an alert on this device when a job finishes, fails or stalls."
          : "For alerts on this device, add Pulse to your Home Screen (Share, then “Add to Home Screen”) and open it from there."}
        {push.error && <span className="block text-xs text-fail">{push.error}</span>}
      </span>
      {push.status === "off" && (
        <Button onClick={push.enable} disabled={push.busy || !push.ready}>
          Turn on alerts
        </Button>
      )}
      <button
        type="button"
        aria-label="Dismiss"
        onClick={() => updateUiSettings({ pushHintDismissed: true })}
        className="text-muted-foreground hover:text-foreground"
      >
        <X className="size-4" />
      </button>
    </div>
  );
}
