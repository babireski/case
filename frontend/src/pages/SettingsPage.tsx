/** Settings screen (`/settings`): one tab per section of the simulation parameters. */
import { useCallback, useEffect, useMemo, useState, type KeyboardEvent, type ReactNode } from "react";
import {
  getSettings,
  getSettingsSchema,
  putSection,
  resetSection,
} from "../api/client";
import {
  NetworkError,
  UnauthorizedError,
  UnavailableError,
  ValidationError,
} from "../api/errors";
import { clearToken } from "../api/token";
import { CorrelationPreview } from "../components/CorrelationPreview";
import { ScenarioEstimates } from "../components/ScenarioEstimates";
import { SensorsTable } from "../components/SensorsTable";
import { SettingsFields } from "../components/SettingsField";
import { TransitionsTable } from "../components/TransitionsTable";
import {
  SECTION_NAMES,
  type SchemaNode,
  type SectionName,
  type SettingsGroup,
  type SettingsSchema,
} from "../types";
import {
  errorPath,
  isLeaf,
  parseDraft,
  setDraftValue,
  toDraft,
  validateSection,
  type DraftGroup,
  type DraftValue,
  type FieldErrors,
} from "../utils/settings";
import "./SettingsPage.css";

/** Tab names, in the order of the file and of the API. */
export const TAB_LABELS: Record<SectionName, string> = {
  transitions: "Transições",
  sensors: "Sensores",
  smoothing: "Suavização",
  correlation: "Correlações",
  rest: "Repouso",
  rotation: "Rotação",
  reservoir: "Reservatório",
  scenarios: "Cenários",
};

/** Props of {@link SettingsPage}. */
export interface SettingsPageProps {
  /** Links to the other screens, shown in the header. */
  navigation?: ReactNode;
  /** Called whenever some tab gains or loses unsaved changes. */
  onDirtyChange?: (dirty: boolean) => void;
}

type Sections<T> = Record<SectionName, T>;

/** Feedback of the last save or reset of a tab. */
interface Notice {
  kind: "ok" | "error";
  text: string;
}

function failureText(error: unknown): string {
  if (error instanceof UnavailableError) return "Banco de dados indisponível";
  if (error instanceof NetworkError) return "Não foi possível conectar à API";
  if (error instanceof ValidationError) return error.message;
  return "Não foi possível concluir a operação. Tente novamente";
}

/** Dotted paths of every field and group of a section, to tell which 422 paths have a place on screen. */
function nodePaths(path: string, fields: Record<string, SchemaNode>, into = new Set<string>()): Set<string> {
  for (const [key, node] of Object.entries(fields)) {
    const child = `${path}.${key}`;
    into.add(child);
    if (!isLeaf(node)) nodePaths(child, node.fields, into);
  }
  return into;
}

function buildDrafts(schema: SettingsSchema, data: Sections<SettingsGroup>): Sections<DraftGroup> {
  return Object.fromEntries(
    SECTION_NAMES.map((name) => [name, toDraft(schema[name].fields, data[name])]),
  ) as Sections<DraftGroup>;
}

/**
 * Tabs with the sections of the simulation parameters, built from the schema of the API.
 *
 * Each tab keeps its own draft, validates it with the bounds of the schema, and has its own
 * Save and Restore default buttons. Save is blocked while a field is invalid. A 422 from the
 * API is shown on the field it names. Unsaved changes are flagged on the tab and before the
 * page is left.
 */
export default function SettingsPage({ navigation, onDirtyChange }: SettingsPageProps) {
  const [schema, setSchema] = useState<SettingsSchema | null>(null);
  const [saved, setSaved] = useState<Sections<SettingsGroup> | null>(null);
  const [drafts, setDrafts] = useState<Sections<DraftGroup> | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [active, setActive] = useState<SectionName>("transitions");
  const [serverErrors, setServerErrors] = useState<Partial<Sections<FieldErrors>>>({});
  const [notices, setNotices] = useState<Partial<Sections<Notice>>>({});
  const [busy, setBusy] = useState<SectionName | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoadError(null);
    Promise.all([getSettingsSchema(controller.signal), getSettings(controller.signal)])
      .then(([loadedSchema, document]) => {
        setSchema(loadedSchema);
        setSaved(document.parameters);
        setDrafts(buildDrafts(loadedSchema, document.parameters));
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        setLoadError(failureText(error));
      });
    return () => controller.abort();
  }, [attempt]);

  const errors = useMemo(() => {
    if (!schema || !drafts) return null;
    return Object.fromEntries(
      SECTION_NAMES.map((name) => [name, validateSection(name, schema[name], drafts[name])]),
    ) as Sections<FieldErrors>;
  }, [schema, drafts]);

  const dirty = useMemo(() => {
    if (!schema || !saved || !drafts) return null;
    return Object.fromEntries(
      SECTION_NAMES.map((name) => [
        name,
        JSON.stringify(drafts[name]) !== JSON.stringify(toDraft(schema[name].fields, saved[name])),
      ]),
    ) as Sections<boolean>;
  }, [schema, saved, drafts]);

  // Values in effect for the estimates: what is typed when valid, otherwise what is saved.
  const effective = useMemo(() => {
    if (!schema || !saved || !drafts || !errors) return null;
    return Object.fromEntries(
      SECTION_NAMES.map((name) => [
        name,
        Object.keys(errors[name]).length === 0
          ? parseDraft(schema[name].fields, drafts[name])
          : saved[name],
      ]),
    ) as Sections<SettingsGroup>;
  }, [schema, saved, drafts, errors]);

  const anyDirty = dirty !== null && Object.values(dirty).some(Boolean);

  useEffect(() => {
    onDirtyChange?.(anyDirty);
  }, [anyDirty, onDirtyChange]);

  useEffect(() => () => onDirtyChange?.(false), [onDirtyChange]);

  useEffect(() => {
    if (!anyDirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [anyDirty]);

  const edit = useCallback((section: SectionName, path: string[], value: DraftValue) => {
    setDrafts((current) =>
      current ? { ...current, [section]: setDraftValue(current[section], path, value) } : current,
    );
    setServerErrors((current) => ({ ...current, [section]: undefined }));
    setNotices((current) => ({ ...current, [section]: undefined }));
  }, []);

  async function save(section: SectionName) {
    if (!schema || !drafts || !errors || Object.keys(errors[section]).length > 0) return;
    setBusy(section);
    setNotices((current) => ({ ...current, [section]: undefined }));
    try {
      const result = await putSection(section, parseDraft(schema[section].fields, drafts[section]));
      setSaved((current) => (current ? { ...current, [section]: result.data } : current));
      setDrafts((current) =>
        current ? { ...current, [section]: toDraft(schema[section].fields, result.data) } : current,
      );
      setServerErrors((current) => ({ ...current, [section]: undefined }));
      setNotices((current) => ({ ...current, [section]: { kind: "ok", text: "Seção salva" } }));
    } catch (error) {
      if (error instanceof UnauthorizedError) {
        clearToken();
        return;
      }
      if (error instanceof ValidationError) {
        const path = errorPath(error.message);
        setServerErrors((current) => ({
          ...current,
          [section]: path
            ? { [path]: error.message.slice(error.message.indexOf(":") + 1).trim() }
            : { "": error.message },
        }));
      }
      setNotices((current) => ({
        ...current,
        [section]: {
          kind: "error",
          // The reason of a 422 is shown on its field, or for the tab as a whole.
          text: `Não foi possível salvar: ${error instanceof ValidationError ? "a API recusou os valores" : failureText(error)}`,
        },
      }));
    } finally {
      setBusy(null);
    }
  }

  async function restore(section: SectionName) {
    if (!schema) return;
    setBusy(section);
    setNotices((current) => ({ ...current, [section]: undefined }));
    try {
      const result = await resetSection(section);
      setSaved((current) => (current ? { ...current, [section]: result.data } : current));
      setDrafts((current) =>
        current ? { ...current, [section]: toDraft(schema[section].fields, result.data) } : current,
      );
      setServerErrors((current) => ({ ...current, [section]: undefined }));
      setNotices((current) => ({ ...current, [section]: { kind: "ok", text: "Padrão restaurado" } }));
    } catch (error) {
      if (error instanceof UnauthorizedError) {
        clearToken();
        return;
      }
      setNotices((current) => ({
        ...current,
        [section]: { kind: "error", text: `Não foi possível restaurar: ${failureText(error)}` },
      }));
    } finally {
      setBusy(null);
    }
  }

  function moveTab(event: KeyboardEvent<HTMLButtonElement>) {
    const offset = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (offset === 0) return;
    event.preventDefault();
    const index = SECTION_NAMES.indexOf(active);
    const next = SECTION_NAMES[(index + offset + SECTION_NAMES.length) % SECTION_NAMES.length] as SectionName;
    setActive(next);
    document.getElementById(`settings-tab-${next}`)?.focus();
  }

  const header = (
    <header className="page-header">
      <h1 className="page-title">Configurações</h1>
      {navigation}
      <button type="button" className="button" onClick={clearToken}>
        Sair
      </button>
    </header>
  );

  if (!schema || !saved || !drafts || !errors || !dirty || !effective) {
    return (
      <main className="page settings-page">
        {header}
        {loadError !== null ? (
          <div className="card" role="alert">
            <p className="form-error">✖ {loadError}</p>
            <button type="button" className="button" onClick={() => setAttempt((value) => value + 1)}>
              Tentar novamente
            </button>
          </div>
        ) : (
          <p role="status">Carregando…</p>
        )}
      </main>
    );
  }

  const section = schema[active];
  const sectionDraft = drafts[active];
  const fieldPaths = nodePaths(active, section.fields);
  const fromServer = serverErrors[active] ?? {};
  const allErrors: FieldErrors = { ...fromServer, ...errors[active] };
  // Messages from the API that name no field on this tab are shown for the tab as a whole.
  const tabMessages = Object.entries(fromServer)
    .filter(([path]) => !fieldPaths.has(path))
    .map(([path, reason]) => (path ? `${path}: ${reason}` : reason));
  const invalid = Object.keys(errors[active]).length > 0;
  const notice = notices[active];
  const change = (path: string[], value: DraftValue) => edit(active, path, value);

  let body: ReactNode;
  switch (active) {
    case "transitions":
      body = <TransitionsTable fields={section.fields} draft={sectionDraft} errors={allErrors} onChange={change} />;
      break;
    case "sensors":
      body = <SensorsTable fields={section.fields} draft={sectionDraft} errors={allErrors} onChange={change} />;
      break;
    default:
      body = (
        <SettingsFields path={active} fields={section.fields} draft={sectionDraft} errors={allErrors} onChange={change} />
      );
  }

  return (
    <main className="page settings-page">
      {header}
      <div role="tablist" aria-label="Seções da configuração" className="settings-tabs">
        {SECTION_NAMES.map((name) => (
          <button
            key={name}
            type="button"
            role="tab"
            id={`settings-tab-${name}`}
            aria-selected={name === active}
            aria-controls={`settings-panel-${name}`}
            tabIndex={name === active ? 0 : -1}
            className={name === active ? "settings-tab settings-tab-active" : "settings-tab"}
            onClick={() => setActive(name)}
            onKeyDown={moveTab}
          >
            {TAB_LABELS[name]}
            {dirty[name] ? (
              <span className="settings-tab-dirty" title="Alterações não salvas">
                {" "}
                ● <span className="visually-hidden">alterações não salvas</span>
              </span>
            ) : null}
          </button>
        ))}
      </div>

      <section
        role="tabpanel"
        id={`settings-panel-${active}`}
        aria-labelledby={`settings-tab-${active}`}
        className="card settings-panel"
      >
        <h2 className="settings-title">{section.title}</h2>
        <p className="settings-section-description">{section.description}</p>
        {section.constraints?.map((text) => (
          <p key={text} className="settings-hint">
            {text}
          </p>
        ))}
        {tabMessages.map((text) => (
          <p key={text} role="alert" className="form-error">
            ✖ {text}
          </p>
        ))}

        {body}

        {active === "correlation" ? <CorrelationPreview fields={section.fields} draft={sectionDraft} /> : null}
        {active === "scenarios" ? <ScenarioEstimates fields={section.fields} parameters={effective} /> : null}

        <div className="settings-actions">
          <button
            type="button"
            className="button"
            disabled={invalid || busy !== null}
            onClick={() => void save(active)}
          >
            Salvar
          </button>
          <button
            type="button"
            className="button"
            disabled={busy !== null}
            onClick={() => void restore(active)}
          >
            Restaurar padrão
          </button>
          {invalid ? (
            <span className="settings-error">✖ Corrija os campos destacados para salvar</span>
          ) : null}
          {dirty[active] ? (
            <span className="settings-unsaved" role="status">
              ● Alterações não salvas
            </span>
          ) : null}
          {notice ? (
            <span
              role={notice.kind === "error" ? "alert" : "status"}
              className={notice.kind === "error" ? "settings-error" : "settings-ok"}
            >
              {notice.kind === "error" ? "✖" : "✔"} {notice.text}
            </span>
          ) : null}
        </div>
      </section>
    </main>
  );
}
