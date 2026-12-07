/** Editable table of the machine status transition probabilities. */
import type { SchemaGroup, SchemaLeaf, SchemaNode } from "../types";
import { STATUS_LABELS } from "../utils/labels";
import {
  STATUS_ORDER,
  SUM_TOLERANCE,
  formatNumber,
  meanDuration,
  parseNumber,
  rowSum,
  type DraftGroup,
  type DraftValue,
  type FieldErrors,
} from "../utils/settings";
import "./SettingsTables.css";

/** Props of {@link TransitionsTable}. */
export interface TransitionsTableProps {
  /** Schema fields of the section: one group per current status. */
  fields: Record<string, SchemaNode>;
  draft: DraftGroup;
  errors: FieldErrors;
  onChange: (path: string[], value: DraftValue) => void;
}

/**
 * One row per current status and one column per next status. Cells of moves the machine
 * cannot make (absent from the schema) are disabled. Each row shows its sum, which must be 1,
 * and the mean duration of the status in readings.
 */
export function TransitionsTable({ fields, draft, errors, onChange }: TransitionsTableProps) {
  return (
    <table className="settings-table">
      <caption>
        Probabilidade de a máquina passar do estado da linha para o estado da coluna a cada leitura
        (de 0 a 1). Cada linha deve somar 1.
      </caption>
      <thead>
        <tr>
          <th scope="col">De \ Para</th>
          {STATUS_ORDER.map((status) => (
            <th scope="col" key={status}>
              {STATUS_LABELS[status]}
            </th>
          ))}
          <th scope="col">Soma</th>
          <th scope="col">Duração média</th>
        </tr>
      </thead>
      <tbody>
        {STATUS_ORDER.map((status) => {
          const group = fields[status] as SchemaGroup | undefined;
          const row = draft[status] as DraftGroup | undefined;
          if (!group || !row) return null;
          const rowPath = `transitions.${status}`;
          const total = rowSum(row);
          const stay = typeof row[status] === "string" ? parseNumber(row[status] as string) : null;
          const duration = stay === null ? null : meanDuration(stay);
          const rowError =
            errors[rowPath] ??
            (total !== null && Math.abs(total - 1) > SUM_TOLERANCE ? "A soma deve ser 1" : undefined);

          return (
            <tr key={status} className={rowError ? "settings-row-invalid" : undefined}>
              <th scope="row">{STATUS_LABELS[status]}</th>
              {STATUS_ORDER.map((target) => {
                const leaf = group.fields[target] as SchemaLeaf | undefined;
                if (!leaf) {
                  return (
                    <td key={target} className="settings-cell-disabled">
                      <input
                        className="settings-input"
                        disabled
                        value="—"
                        aria-label={`Transição de ${STATUS_LABELS[status]} para ${STATUS_LABELS[target]} não permitida`}
                        readOnly
                      />
                    </td>
                  );
                }
                const path = `${rowPath}.${target}`;
                const error = errors[path];
                return (
                  <td key={target} className={error ? "settings-field-invalid" : undefined}>
                    <input
                      className={error ? "settings-input settings-input-invalid" : "settings-input"}
                      type="text"
                      inputMode="decimal"
                      title={leaf.description}
                      aria-label={leaf.label}
                      aria-invalid={error ? true : undefined}
                      aria-describedby={error ? `settings-${path}-error` : undefined}
                      value={row[target] as string}
                      onChange={(event) => onChange([status, target], event.target.value)}
                    />
                    {error ? (
                      <small id={`settings-${path}-error`} className="settings-error">
                        ✖ {error}
                      </small>
                    ) : null}
                  </td>
                );
              })}
              <td className="settings-sum">
                {total === null ? "—" : formatNumber(total)}
                {rowError ? (
                  <small className="settings-error" id={`settings-${rowPath}-error`}>
                    ✖ {rowError}
                  </small>
                ) : (
                  <small className="settings-ok">✔ soma 1</small>
                )}
              </td>
              <td>
                {stay === null
                  ? "—"
                  : duration === null
                    ? "Nunca sai do estado"
                    : `${formatNumber(duration)} leituras`}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
