/** Editable fields of the settings screen, built from the schema. */
import type { SchemaGroup, SchemaLeaf, SchemaNode } from "../types";
import { formatInterval, isLeaf, type DraftGroup, type DraftValue, type FieldErrors } from "../utils/settings";
import "./SettingsField.css";

/** Props of {@link SettingsField}. */
export interface SettingsFieldProps {
  /** Unique DOM id prefix. */
  id: string;
  leaf: SchemaLeaf;
  value: DraftValue;
  /** Reason the value is not valid, if any. */
  error?: string;
  onChange: (value: DraftValue) => void;
  /** Hide the label visually (it stays available to screen readers), for use inside tables. */
  hideLabel?: boolean;
}

/**
 * One field: label with unit, input (two for a range), allowed interval, effect description
 * and, when the value is invalid, the highlighted field with the reason.
 */
export function SettingsField({ id, leaf, value, error, onChange, hideLabel = false }: SettingsFieldProps) {
  const describedBy = `${id}-interval${error ? ` ${id}-error` : ""}`;
  const range = Array.isArray(value);
  const inputClass = error ? "settings-input settings-input-invalid" : "settings-input";

  return (
    <div className={error ? "settings-field settings-field-invalid" : "settings-field"}>
      <label htmlFor={range ? `${id}-0` : id} className={hideLabel ? "visually-hidden" : "settings-label"}>
        {leaf.label}
        {leaf.unit ? <span className="settings-unit"> ({leaf.unit})</span> : null}
      </label>
      {Array.isArray(value) ? (
        <div className="settings-range">
          {([0, 1] as const).map((index) => (
            <input
              key={index}
              id={`${id}-${index}`}
              className={inputClass}
              type="text"
              inputMode="decimal"
              aria-label={index === 0 ? undefined : `${leaf.label} (máximo)`}
              aria-describedby={describedBy}
              aria-invalid={error ? true : undefined}
              value={value[index]}
              onChange={(event) => {
                const next: [string, string] = [value[0], value[1]];
                next[index] = event.target.value;
                onChange(next);
              }}
            />
          ))}
        </div>
      ) : (
        <input
          id={id}
          className={inputClass}
          type="text"
          inputMode="decimal"
          placeholder={leaf.nullable ? "automático" : undefined}
          aria-describedby={describedBy}
          aria-invalid={error ? true : undefined}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
      <p id={`${id}-interval`} className="settings-hint">
        Intervalo permitido: {formatInterval(leaf)}
        {range ? " (mínimo e máximo)" : ""}
      </p>
      <p className="settings-description">{leaf.description}</p>
      {error ? (
        <p id={`${id}-error`} className="settings-error">
          ✖ {error}
        </p>
      ) : null}
    </div>
  );
}

/** Props of {@link SettingsFields}. */
export interface SettingsFieldsProps {
  /** Dotted path of the group, starting at the section name. */
  path: string;
  fields: Record<string, SchemaNode>;
  draft: DraftGroup;
  errors: FieldErrors;
  /** Called with the path of keys below the group and the new text. */
  onChange: (path: string[], value: DraftValue) => void;
  /** Keys above this group, used to build the path passed to `onChange`. */
  prefix?: string[];
}

/** Render every field of a group, with nested groups as labelled sets. */
export function SettingsFields({ path, fields, draft, errors, onChange, prefix = [] }: SettingsFieldsProps) {
  return (
    <>
      {Object.entries(fields).map(([key, node]) => {
        const child = `${path}.${key}`;
        const keys = [...prefix, key];
        if (isLeaf(node)) {
          return (
            <SettingsField
              key={key}
              id={`settings-${child}`}
              leaf={node}
              value={draft[key] as DraftValue}
              error={errors[child]}
              onChange={(value) => onChange(keys, value)}
            />
          );
        }
        const group: SchemaGroup = node;
        return (
          <fieldset key={key} className={errors[child] ? "settings-group settings-field-invalid" : "settings-group"}>
            <legend>{group.label}</legend>
            {errors[child] ? <p className="settings-error">✖ {errors[child]}</p> : null}
            <SettingsFields
              path={child}
              fields={group.fields}
              draft={draft[key] as DraftGroup}
              errors={errors}
              onChange={onChange}
              prefix={keys}
            />
          </fieldset>
        );
      })}
    </>
  );
}
