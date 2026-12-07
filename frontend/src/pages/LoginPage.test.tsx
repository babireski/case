import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import LoginPage from "./LoginPage";

const fetchMock = vi.fn();

beforeEach(() => {
  sessionStorage.clear();
  fetchMock.mockReset();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function submit() {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Usuário"), "admin");
  await user.type(screen.getByLabelText("Senha"), "segredo");
  await user.click(screen.getByRole("button", { name: "Entrar" }));
}

describe("LoginPage", () => {
  it("calls onLogin after a successful login", async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ access_token: "t", token_type: "bearer", expires_in: 60 }), {
        status: 200,
      }),
    );
    const onLogin = vi.fn();
    render(<LoginPage onLogin={onLogin} />);
    await submit();
    await waitFor(() => expect(onLogin).toHaveBeenCalledTimes(1));
  });

  it("shows the invalid credentials message on 401", async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ detail: "Credenciais inválidas" }), { status: 401 }),
    );
    const onLogin = vi.fn();
    render(<LoginPage onLogin={onLogin} />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Usuário ou senha inválidos");
    expect(onLogin).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Entrar" })).toBeEnabled();
  });

  it("shows the connection message on network errors", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    render(<LoginPage onLogin={vi.fn()} />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Não foi possível conectar à API");
  });

  it("disables the button while submitting", async () => {
    let resolve!: (response: Response) => void;
    fetchMock.mockReturnValue(new Promise<Response>((r) => (resolve = r)));
    render(<LoginPage onLogin={vi.fn()} />);
    await submit();
    expect(screen.getByRole("button", { name: "Entrar" })).toBeDisabled();
    resolve(new Response(JSON.stringify({ detail: "x" }), { status: 401 }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Entrar" })).toBeEnabled());
  });
});
