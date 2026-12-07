import type { Reading, SensorId } from "../types";
import { statusLabel } from "../utils/labels";
import { formatValue } from "../utils/readings";
import "./StatusIndicators.css";

/** Props of {@link StatusIndicators}. */
export interface StatusIndicatorsProps {
  /** Latest reading of each sensor; absent sensors are shown as "Sem dados". */
  latest: Partial<Record<SensorId, Reading>>;
}

interface Look {
  icon: string;
  tone: "normal" | "warning" | "critical" | "neutral";
}

const STATUS_LOOK: Record<string, Look> = {
  RUNNING: { icon: "▶", tone: "normal" },
  IDLE: { icon: "⏸", tone: "neutral" },
  MAINTENANCE: { icon: "🔧", tone: "warning" },
  FAILURE: { icon: "✖", tone: "critical" },
};

const UNKNOWN_LOOK: Look = { icon: "?", tone: "neutral" };

function Indicator({
  title,
  icon,
  text,
  tone,
  emphasis = false,
}: {
  title: string;
  icon: string;
  text: string;
  tone: Look["tone"];
  emphasis?: boolean;
}) {
  return (
    <div
      className={`card indicator indicator-${tone}${emphasis ? " indicator-emphasis" : ""}`}
      role="status"
      aria-live="polite"
      aria-label={title}
    >
      <h3 className="card-title">{title}</h3>
      <p className="indicator-state">
        <span className="indicator-icon" aria-hidden="true">
          {icon}
        </span>
        <span className="indicator-text">{text}</span>
      </p>
    </div>
  );
}

/** Indicators of the machine status (S04) and the safety barrier (S06). */
export function StatusIndicators({ latest }: StatusIndicatorsProps) {
  const machine = latest.S04;
  const barrier = latest.S06;

  const status = typeof machine?.value === "string" ? machine.value : undefined;
  const look =
    status === undefined
      ? UNKNOWN_LOOK
      : Object.hasOwn(STATUS_LOOK, status)
        ? (STATUS_LOOK[status] as Look)
        : UNKNOWN_LOOK;

  const active = typeof barrier?.value === "boolean" ? barrier.value : undefined;

  return (
    <div className="status-indicators">
      <Indicator
        title="Status da máquina"
        icon={status === undefined ? "–" : look.icon}
        text={status === undefined ? "Sem dados" : statusLabel(status)}
        tone={status === undefined ? "neutral" : look.tone}
      />
      <Indicator
        title="Barreira de segurança"
        icon={active === undefined ? "–" : active ? "✔" : "✖"}
        text={
          active === undefined || !barrier ? "Sem dados" : formatValue(barrier)
        }
        tone={active === undefined ? "neutral" : active ? "normal" : "critical"}
        emphasis={active === false}
      />
    </div>
  );
}

export default StatusIndicators;
