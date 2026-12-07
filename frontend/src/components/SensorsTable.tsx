/** Table of the step and starting value of each sensor. */
import type { SchemaGroup, SchemaLeaf, SchemaNode, SensorId } from "../types";
import { SENSORS } from "../utils/sensors";
import { formatNumber, type DraftGroup, type DraftValue, type FieldErrors } from "../utils/settings";
import { SettingsField } from "./SettingsField";
import "./SettingsTables.css";

/** Props of {@link SensorsTable}. */
export interface SensorsTableProps {
  /** Schema fields of the section: one group per sensor. */
  fields: Record<string, SchemaNode>;
  draft: DraftGroup;
  errors: FieldErrors;
  onChange: (path: string[], value: DraftValue) => void;
}

/** One row per sensor (name, unit and range) with its maximum step and starting value. */
export function SensorsTable({ fields, draft, errors, onChange }: SensorsTableProps) {
  return (
    <table className="settings-table">
      <caption>Passo máximo por leitura e valor inicial de cada sensor que varia por passeio aleatório.</caption>
      <thead>
        <tr>
          <th scope="col">Sensor</th>
          <th scope="col">Unidade</th>
          <th scope="col">Faixa do sensor</th>
          <th scope="col">Passo máximo</th>
          <th scope="col">Valor inicial</th>
        </tr>
      </thead>
      <tbody>
        {Object.entries(fields).map(([identifier, node]) => {
          const group = node as SchemaGroup;
          const row = draft[identifier] as DraftGroup;
          const sensor = SENSORS[identifier as SensorId];
          return (
            <tr key={identifier}>
              <th scope="row">
                {sensor?.name ?? identifier} <span className="settings-unit">({identifier})</span>
              </th>
              <td>{sensor?.unit ?? "—"}</td>
              <td>
                {sensor && sensor.minimum !== null && sensor.maximum !== null
                  ? `${formatNumber(sensor.minimum)} a ${formatNumber(sensor.maximum)}`
                  : "—"}
              </td>
              {(["step", "initial"] as const).map((key) => {
                const leaf = group.fields[key] as SchemaLeaf;
                const path = `sensors.${identifier}.${key}`;
                return (
                  <td key={key}>
                    <SettingsField
                      id={`settings-${path}`}
                      leaf={leaf}
                      value={row[key] as DraftValue}
                      error={errors[path]}
                      onChange={(value) => onChange([identifier, key], value)}
                      hideLabel
                    />
                  </td>
                );
              })}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
