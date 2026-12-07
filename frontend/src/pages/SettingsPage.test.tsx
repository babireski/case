/** Component tests of the settings screen, with the client stubbed and the real schema and parameters as fixtures. */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as client from "../api/client";
import { ValidationError } from "../api/errors";
import parametersFixture from "../test/parameters.fixture.json";
import schemaFixture from "../test/schema.fixture.json";
import { SECTION_NAMES, type SettingsDocument, type SettingsSchema } from "../types";
import SettingsPage, { TAB_LABELS } from "./SettingsPage";

vi.mock("../api/client", () => ({
  getSettings: vi.fn(),
  getSettingsSchema: vi.fn(),
  putSection: vi.fn(),
  resetSection: vi.fn(),
}));

const schema = schemaFixture as unknown as SettingsSchema;
const document: SettingsDocument = {
  parameters: parametersFixture as unknown as SettingsDocument["parameters"],
  updated_at: "2025-01-01T00:00:00Z",
};

beforeEach(() => {
  vi.mocked(client.getSettings).mockResolvedValue(structuredClone(document));
  vi.mocked(client.getSettingsSchema).mockResolvedValue(structuredClone(schema));
  vi.mocked(client.putSection).mockReset();
  vi.mocked(client.resetSection).mockReset();
});

async function openPage(props: Parameters<typeof SettingsPage>[0] = {}) {
  const user = userEvent.setup();
  render(<SettingsPage {...props} />);
  await screen.findByRole("tablist");
  return user;
}

async function openTab(user: ReturnType<typeof userEvent.setup>, name: keyof typeof TAB_LABELS) {
  await user.click(screen.getByRole("tab", { name: new RegExp(TAB_LABELS[name]) }));
}

async function typeInto(user: ReturnType<typeof userEvent.setup>, input: HTMLElement, text: string) {
  await user.clear(input);
  await user.type(input, text);
}

const saveButton = () => screen.getByRole("button", { name: "Salvar" });

describe("SettingsPage tabs", () => {
  it("renders one tab per section in the order of the file", async () => {
    await openPage();
    const tabs = screen.getAllByRole("tab").map((tab) => tab.textContent?.trim());
    expect(tabs).toEqual(SECTION_NAMES.map((name) => TAB_LABELS[name]));
    expect(SECTION_NAMES).toEqual(Object.keys(schemaFixture));
    expect(screen.getByRole("tab", { selected: true })).toHaveTextContent(TAB_LABELS.transitions);
  });

  it("shows label, unit, interval and description from the schema", async () => {
    const user = await openPage();
    await openTab(user, "rest");

    const pressure = schema.rest.fields.pressure as { label: string; description: string; unit: string };
    const input = screen.getByLabelText(`${pressure.label} (${pressure.unit})`);
    expect(input).toHaveValue("100");
    expect(screen.getByRole("heading", { name: schema.rest.title })).toBeInTheDocument();
    expect(screen.getByText(pressure.description)).toBeInTheDocument();
    expect(screen.getByText(/Intervalo permitido: de 0 a 250 bar/)).toBeInTheDocument();
  });
});

describe("SettingsPage validation", () => {
  it("blocks Save when a value is outside the schema interval", async () => {
    const user = await openPage();
    await openTab(user, "rest");

    const input = screen.getByLabelText(/Pressão de repouso/);
    await typeInto(user, input, "300");

    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText(/Deve estar entre 0 e 250/)).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();
    await user.click(saveButton());
    expect(client.putSection).not.toHaveBeenCalled();

    await typeInto(user, input, "120");
    expect(saveButton()).toBeEnabled();
  });

  it("shows a 422 from the API on the field it names", async () => {
    vi.mocked(client.putSection).mockRejectedValue(
      new ValidationError("rest.pressure: pressão incompatível com os sensores"),
    );
    const user = await openPage();
    await openTab(user, "rest");

    const input = screen.getByLabelText(/Pressão de repouso/);
    await typeInto(user, input, "120");
    await user.click(saveButton());

    await waitFor(() => expect(input).toHaveAttribute("aria-invalid", "true"));
    expect(client.putSection).toHaveBeenCalledWith("rest", { pressure: 120, humidity: 60 });
    expect(screen.getByText(/pressão incompatível com os sensores/)).toBeInTheDocument();
    expect(screen.getByText(/Não foi possível salvar/)).toBeInTheDocument();
  });

  it("saves the section and clears the unsaved mark", async () => {
    vi.mocked(client.putSection).mockResolvedValue({
      section: "rest",
      data: { pressure: 120, humidity: 60 },
      updated_at: "2025-01-02T00:00:00Z",
    });
    const user = await openPage();
    await openTab(user, "rest");
    await typeInto(user, screen.getByLabelText(/Pressão de repouso/), "120");
    expect(screen.getByText(/Alterações não salvas/)).toBeInTheDocument();

    await user.click(saveButton());

    expect(await screen.findByText(/Seção salva/)).toBeInTheDocument();
    expect(screen.queryByText("● Alterações não salvas")).not.toBeInTheDocument();
  });
});

describe("SettingsPage restore default", () => {
  it("calls the reset of the active section and shows the returned values", async () => {
    vi.mocked(client.resetSection).mockResolvedValue({
      section: "rest",
      data: { pressure: 100, humidity: 60 },
      updated_at: "2025-01-02T00:00:00Z",
    });
    const user = await openPage();
    await openTab(user, "rest");
    const input = screen.getByLabelText(/Pressão de repouso/);
    await typeInto(user, input, "150");

    await user.click(screen.getByRole("button", { name: "Restaurar padrão" }));

    await waitFor(() => expect(input).toHaveValue("100"));
    expect(client.resetSection).toHaveBeenCalledTimes(1);
    expect(client.resetSection).toHaveBeenCalledWith("rest");
    expect(screen.getByText(/Padrão restaurado/)).toBeInTheDocument();
  });
});

describe("SettingsPage unsaved changes", () => {
  it("flags the tab, reports the state and warns before leaving the page", async () => {
    const onDirtyChange = vi.fn();
    const user = await openPage({ onDirtyChange });
    expect(onDirtyChange).toHaveBeenLastCalledWith(false);
    await openTab(user, "rest");

    const input = screen.getByLabelText(/Pressão de repouso/);
    await typeInto(user, input, "120");

    const tab = screen.getByRole("tab", { name: new RegExp(TAB_LABELS.rest) });
    expect(within(tab).getByText("alterações não salvas")).toBeInTheDocument();
    expect(onDirtyChange).toHaveBeenLastCalledWith(true);
    const event = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(event);
    expect(event.defaultPrevented).toBe(true);

    await typeInto(user, input, "100");
    expect(within(tab).queryByText("alterações não salvas")).not.toBeInTheDocument();
    expect(onDirtyChange).toHaveBeenLastCalledWith(false);
    const clean = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(clean);
    expect(clean.defaultPrevented).toBe(false);
  });
});

describe("SettingsPage transitions table", () => {
  it("disables the cells of moves the machine cannot make", async () => {
    await openPage();

    const blocked = screen.getByLabelText(/Transição de Operando para Manutenção não permitida/);
    expect(blocked).toBeDisabled();
    // An allowed move is editable and shows the probability of the file.
    expect(screen.getByLabelText("IDLE para RUNNING")).toBeEnabled();
    expect(screen.getByLabelText("IDLE para RUNNING")).toHaveValue("0.2");
  });

  it("blocks Save when a row does not sum to 1 and allows it again when it does", async () => {
    const user = await openPage();

    const cell = screen.getByLabelText("IDLE para RUNNING");
    await typeInto(user, cell, "0.3");

    expect(screen.getByText(/As probabilidades devem somar 1/)).toBeInTheDocument();
    expect(saveButton()).toBeDisabled();

    await typeInto(user, screen.getByLabelText("Permanecer em IDLE"), "0.7");
    expect(screen.queryByText(/As probabilidades devem somar 1/)).not.toBeInTheDocument();
    expect(saveButton()).toBeEnabled();
  });
});
