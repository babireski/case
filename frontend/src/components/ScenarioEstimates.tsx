/** Estimated time until each scenario raises its alert. */
import type { SchemaGroup, SchemaNode, SectionName, SettingsGroup } from "../types";
import { ALERT_LIMITS, cyclesToAlert, describeEstimate, type ScenarioName } from "../utils/settings";
import "./SettingsTables.css";

/** Props of {@link ScenarioEstimates}. */
export interface ScenarioEstimatesProps {
  /** Schema fields of the section: one group per scenario. */
  fields: Record<string, SchemaNode>;
  /** Parameters in effect: valid values typed on the screen, or the saved ones. */
  parameters: Record<SectionName, SettingsGroup>;
}

const ALERT_TEXT: Record<ScenarioName, string> = {
  overheat: `temperatura acima de ${ALERT_LIMITS.temperature} °C`,
  overpressure: `pressão acima de ${ALERT_LIMITS.pressure} bar`,
  overspeed: `rotação acima de ${ALERT_LIMITS.rotation} RPM`,
  drain: `nível abaixo de ${ALERT_LIMITS.reservoir}%`,
};

/**
 * Time to the alert of each scenario. It is an estimate without noise, from a typical starting
 * point (see `cyclesToAlert`), not a promise for a given run.
 */
export function ScenarioEstimates({ fields, parameters }: ScenarioEstimatesProps) {
  return (
    <table className="settings-table">
      <caption>
        Tempo estimado até o alerta. É uma estimativa sem ruído, a partir de um ponto de partida
        típico; cada execução pode variar.
      </caption>
      <thead>
        <tr>
          <th scope="col">Cenário</th>
          <th scope="col">Alerta</th>
          <th scope="col">Tempo estimado</th>
        </tr>
      </thead>
      <tbody>
        {(Object.keys(ALERT_TEXT) as ScenarioName[])
          .filter((name) => name in fields)
          .map((name) => (
            <tr key={name}>
              <th scope="row">{(fields[name] as SchemaGroup).label}</th>
              <td>{ALERT_TEXT[name]}</td>
              <td>{describeEstimate(cyclesToAlert(name, parameters))}</td>
            </tr>
          ))}
      </tbody>
    </table>
  );
}
