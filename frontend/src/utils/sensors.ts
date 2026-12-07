import type { SensorId } from "../types";

/** Display description of a sensor. */
export interface SensorInfo {
  identifier: SensorId;
  /** Name shown to the user, in Portuguese. */
  name: string;
  datatype: "float" | "int" | "float_list" | "str" | "bool";
  unit: string | null;
  minimum: number | null;
  maximum: number | null;
}

// Mirrors the backend catalog (shared/sensors.py). Keep both in sync.
const CATALOG: SensorInfo[] = [
  { identifier: "S01", name: "Temperatura", datatype: "float", unit: "°C", minimum: 20, maximum: 1000 },
  { identifier: "S02", name: "Pressão", datatype: "float", unit: "bar", minimum: 0, maximum: 250 },
  { identifier: "S03", name: "Vibração", datatype: "float_list", unit: "RMS", minimum: 0, maximum: 1 },
  { identifier: "S04", name: "Status da máquina", datatype: "str", unit: null, minimum: null, maximum: null },
  { identifier: "S05", name: "Contador de peças", datatype: "int", unit: "unidades", minimum: 0, maximum: null },
  { identifier: "S06", name: "Barreira de segurança", datatype: "bool", unit: null, minimum: null, maximum: null },
  { identifier: "S07", name: "Consumo elétrico", datatype: "float", unit: "kW", minimum: 10, maximum: 150 },
  { identifier: "S08", name: "Umidade", datatype: "float", unit: "%", minimum: 30, maximum: 90 },
  { identifier: "S09", name: "Rotação", datatype: "int", unit: "RPM", minimum: 0, maximum: 3600 },
  { identifier: "S10", name: "Nível do reservatório", datatype: "float", unit: "%", minimum: 0, maximum: 100 },
];

/** Sensor catalog indexed by identifier. */
export const SENSORS: Record<SensorId, SensorInfo> = Object.fromEntries(
  CATALOG.map((sensor) => [sensor.identifier, sensor]),
) as Record<SensorId, SensorInfo>;

/** Sensor identifiers in catalog order. */
export const SENSOR_IDS: SensorId[] = CATALOG.map((sensor) => sensor.identifier);
