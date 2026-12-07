/** Login screen of the dashboard. */
import { useState, type FormEvent } from "react";
import { login } from "../api/client";
import { NetworkError, UnauthorizedError } from "../api/errors";

/** Props of {@link LoginPage}. */
export interface LoginPageProps {
  /** Called after the token is stored. */
  onLogin: () => void;
}

function messageFor(error: unknown): string {
  if (error instanceof UnauthorizedError) return "Usuário ou senha inválidos";
  if (error instanceof NetworkError) return "Não foi possível conectar à API";
  return "Não foi possível entrar. Tente novamente";
}

/** Form with user name and password. Shows an error message when the login fails. */
export default function LoginPage({ onLogin }: LoginPageProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await login(username, password);
    } catch (caught) {
      setError(messageFor(caught));
      setSubmitting(false);
      return;
    }
    onLogin();
  }

  return (
    <main className="page login-page">
      <h1 className="page-title">Painel de Telemetria</h1>
      <form className="card login-form" onSubmit={handleSubmit}>
        <h2 className="card-title">Entrar</h2>
        <div className="form-field">
          <label htmlFor="login-username">Usuário</label>
          <input
            id="login-username"
            name="username"
            type="text"
            autoComplete="username"
            required
            value={username}
            onChange={(event) => setUsername(event.target.value)}
          />
        </div>
        <div className="form-field">
          <label htmlFor="login-password">Senha</label>
          <input
            id="login-password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />
        </div>
        {error !== null && (
          <p role="alert" className="form-error">
            ✖ {error}
          </p>
        )}
        <button type="submit" className="button" disabled={submitting}>
          Entrar
        </button>
      </form>
    </main>
  );
}
