import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App";
import { clearToken, setToken } from "./api/token";

beforeEach(() => {
  sessionStorage.clear();
});

describe("App", () => {
  it("shows the login page when there is no token", () => {
    render(<App />);
    expect(screen.getByRole("button", { name: "Entrar" })).toBeInTheDocument();
  });

  it("shows the dashboard when there is a valid token", () => {
    setToken("abc", 60);
    render(<App />);
    expect(
      screen.getByRole("heading", { level: 1, name: "Painel de Telemetria" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sair" })).toBeInTheDocument();
  });

  it("returns to the login page when the token is cleared", () => {
    setToken("abc", 60);
    render(<App />);
    act(() => clearToken());
    expect(screen.getByRole("button", { name: "Entrar" })).toBeInTheDocument();
  });

  it("returns to the login page on Sair", async () => {
    setToken("abc", 60);
    render(<App />);
    await userEvent.setup().click(screen.getByRole("button", { name: "Sair" }));
    expect(screen.getByRole("button", { name: "Entrar" })).toBeInTheDocument();
  });
});
