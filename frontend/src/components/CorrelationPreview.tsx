/** Preview of the correlation targets at fixed rotations. */
import type { SchemaGroup, SchemaLeaf, SchemaNode } from "../types";
import {
  PREVIEW_ROTATIONS,
  formatNumber,
  lineTarget,
  parseNumber,
  type DraftGroup,
} from "../utils/settings";
import "./SettingsTables.css";

/** Props of {@link CorrelationPreview}. */
export interface CorrelationPreviewProps {
  /** Schema fields of the section: one group per correlated sensor. */
  fields: Record<string, SchemaNode>;
  draft: DraftGroup;
}

/** Target of temperature, vibration and power (base + slope × rotation) at 0, 1800 and 3600 RPM. */
export function CorrelationPreview({ fields, draft }: CorrelationPreviewProps) {
  return (
    <table className="settings-table settings-preview">
      <caption>Prévia do alvo em função da rotação, com os valores digitados.</caption>
      <thead>
        <tr>
          <th scope="col">Sensor</th>
          {PREVIEW_ROTATIONS.map((rotation) => (
            <th scope="col" key={rotation}>
              {rotation} RPM
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {Object.entries(fields).map(([key, node]) => {
          const group = node as SchemaGroup;
          const line = draft[key] as DraftGroup;
          const base = parseNumber(line.base as string);
          const slope = parseNumber(line.slope as string);
          const unit = (group.fields.base as SchemaLeaf).unit;
          return (
            <tr key={key}>
              <th scope="row">{group.label}</th>
              {PREVIEW_ROTATIONS.map((rotation) => (
                <td key={rotation}>
                  {base === null || slope === null
                    ? "—"
                    : `${formatNumber(lineTarget(base, slope, rotation))}${unit ? ` ${unit}` : ""}`}
                </td>
              ))}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
