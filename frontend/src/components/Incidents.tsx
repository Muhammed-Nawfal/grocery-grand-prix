import { useState } from "react";
import { clock } from "../lib";
import type { Incident, IncidentStatus } from "../types";

const STATUS: Record<IncidentStatus, { label: string; classes: string }> = {
  firing: { label: "Firing", classes: "bg-f1/20 text-red-300" },
  resolved: { label: "Resolved", classes: "bg-go/20 text-go" },
  resolved_via_fallback: { label: "Resolved via fallback", classes: "bg-flag/15 text-flag" },
  needs_human: { label: "Needs human", classes: "bg-f1/30 text-red-200" },
};

/** One plain-English line for the Team Radio feed. */
export function incidentRadio(incident: Incident): { urgent: boolean; text: string } {
  const s = incident.store;
  const sent = incident.alert ? ` ${incident.alert}.` : "";
  switch (incident.status) {
    case "firing":
      return { urgent: true, text: `Incident open: ${s} ${incident.kind === "blocked" ? "was blocked" : "failed"}. We're on it, retrying.${sent}` };
    case "resolved":
      return { urgent: false, text: `Incident resolved: ${s} recovered on a retry.${sent}` };
    case "resolved_via_fallback":
      return { urgent: false, text: `Incident resolved via fallback: ${s} prices are estimates.${sent}` };
    case "needs_human":
      return { urgent: true, text: `${s} needs a human. The race goes on without it.${sent}` };
  }
}

const ALERT_CLASSES: Record<Incident["alert_state"], string> = {
  none: "text-muted",
  sending: "text-flag",
  sent: "text-go",
  error: "text-red-300 font-semibold",
  not_connected: "text-muted",
  simulated: "text-muted",
};

function IncidentDetail({ incident }: { incident: Incident }) {
  const t0 = incident.created_at;
  return (
    <div className="mt-3 space-y-3 border-t border-edge pt-3 text-xs">
      <dl className="grid grid-cols-[88px_1fr] gap-x-3 gap-y-1">
        <dt className="text-muted">Problem</dt>
        <dd className="break-words">{incident.problem}</dd>
        <dt className="text-muted">Session</dt>
        <dd>
          {incident.session_url ? (
            <a href={incident.session_url} target="_blank" rel="noreferrer" className="font-semibold text-f1 hover:underline">
              Watch what the browser saw ↗
            </a>
          ) : (
            "–"
          )}
        </dd>
        <dt className="text-muted">Exit IP</dt>
        <dd className="num break-words">{incident.exit_ip ? `${incident.exit_ip}${incident.exit_org ? ` · ${incident.exit_org}` : ""}` : "not reported"}</dd>
        <dt className="text-muted">Retries</dt>
        <dd className="num">{incident.retries} · step {incident.steps}</dd>
        <dt className="text-muted">Reference</dt>
        <dd className="num break-all">{incident.reference_id ?? "none given"}</dd>
        <dt className="text-muted">incident.io</dt>
        <dd className={ALERT_CLASSES[incident.alert_state]}>{incident.alert ?? "queued"}</dd>
      </dl>

      <ol className="space-y-1.5 border-l border-edge pl-3" aria-label="Timeline">
        {incident.timeline.map((event, i) => (
          <li key={i} className="flex gap-2">
            <span className="num w-10 shrink-0 text-muted">+{clock(Math.max(0, event.at - t0))}</span>
            <span>{event.text}</span>
          </li>
        ))}
      </ol>

      <details className="rounded-lg bg-asphalt p-2">
        <summary className="cursor-pointer select-none font-semibold text-muted">incident.io alert payload (JSON)</summary>
        <pre className="mt-2 max-h-56 overflow-x-auto overflow-y-auto whitespace-pre-wrap break-words text-[11px] leading-snug text-muted">
          {JSON.stringify(incident.alert_payload, null, 2)}
        </pre>
      </details>
    </div>
  );
}

/** The incident list: one row per red flag, with a "View incident" button that opens its timeline. */
export function Incidents({ incidents }: { incidents: Incident[] }) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <section aria-label="Incidents" className="rounded-2xl border border-edge bg-pit p-4">
      <h2 className="mb-3 text-[10px] font-bold uppercase tracking-[0.25em] text-muted">Incidents</h2>
      {incidents.length === 0 ? (
        <p className="text-xs text-muted">All clear. No red flags so far.</p>
      ) : (
        <ul className="space-y-2">
          {incidents.map((incident) => {
            const status = STATUS[incident.status];
            const isOpen = open === incident.id;
            return (
              <li key={incident.id} className="rounded-lg bg-asphalt p-3">
                <div className="flex items-center gap-2">
                  <span className="font-bold">{incident.store}</span>
                  <span className={`rounded px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide ${status.classes}`}>{status.label}</span>
                  <button
                    type="button"
                    onClick={() => setOpen(isOpen ? null : incident.id)}
                    aria-expanded={isOpen}
                    className="ml-auto text-xs font-semibold text-f1 hover:underline"
                  >
                    {isOpen ? "Hide incident" : "View incident"}
                  </button>
                </div>
                {isOpen && <IncidentDetail incident={incident} />}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
