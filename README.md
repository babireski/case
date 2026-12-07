# Painel Web de Monitoramento e Ingestão de Dados de Telemetria

Case do processo seletivo SENAI 03067/2026. O sistema simula sensores de uma máquina industrial, grava as leituras no MongoDB, expõe os dados por uma API REST com streaming (SSE) e os mostra em um painel web em tempo real, com alertas e uma tela para ajustar a simulação.

Fluxo de dados: `Simulator → MongoDB → API → Dashboard`. O painel nunca acessa o banco diretamente.

## Sumário

1. [Pré-requisitos](#pré-requisitos)
2. [Instalação e execução](#instalação-e-execução)
3. [Arquitetura](#arquitetura)
4. [Decisões relevantes](#decisões-relevantes)
5. [Roteiro de demonstração](#roteiro-de-demonstração)
6. [Alterar probabilidades e parâmetros da simulação](#alterar-probabilidades-e-parâmetros-da-simulação)
7. [Testes e CI](#testes-e-ci)
8. [Estrutura do projeto](#estrutura-do-projeto)
9. [Endpoints da API](#endpoints-da-api)
10. [Limitações conhecidas](#limitações-conhecidas)

## Pré-requisitos

- Docker com o plugin Docker Compose (`docker compose`).
- `make` é opcional. Todos os alvos do `Makefile` são atalhos para comandos `docker` e `docker compose`.
- Não é preciso ter Python nem Node no host: os testes rodam em contêineres (`python:3.12-slim` e `node:22-alpine`).

## Instalação e execução

```bash
git clone <url-do-repositório> case
cd case
cp .env.example .env     # opcional, mas recomendado (veja abaixo)
make up                  # equivale a: docker compose up -d --build
```

Sem `make`, use diretamente `docker compose up -d --build`.

| Serviço | URL / porta no host | Observação |
|---|---|---|
| Dashboard | http://localhost:8080 | nginx servindo o build do React; muda com `FRONTEND_PORT` |
| API (Swagger) | http://localhost:8000/docs | documentação OpenAPI gerada pelo FastAPI; muda com `API_PORT` |
| API (saúde) | http://localhost:8000/api/health | pública |
| MongoDB | `localhost:27017` | exposto para desenvolvimento (mongosh, Compass); muda com `MONGO_PORT` |

O dashboard também alcança a API pelo mesmo endereço (`http://localhost:8080/api/...`), porque o nginx faz proxy de `/api` para o serviço `api`.

**Credenciais padrão:** usuário `admin`, senha `admin` (valores de desenvolvimento definidos no `docker-compose.yml` quando não há `.env`).

> **Aviso sobre segredos.** Sem `.env`, o `JWT_SECRET` é `development-only-signing-key-change-me` e a senha é `admin`. Isso serve só para demonstração local. Antes de qualquer uso compartilhado, copie `.env.example` para `.env` e troque `JWT_SECRET` (valor aleatório com pelo menos 32 caracteres) e `ADMIN_PASSWORD`. O `.env.example` traz `ADMIN_PASSWORD=change-me`, que também deve ser substituído.

Variáveis do `.env` (todas opcionais): `API_PORT`, `FRONTEND_PORT`, `MONGO_PORT`, `JWT_SECRET`, `ADMIN_USER`, `ADMIN_PASSWORD`, `SCENARIO`, `INTERVAL` (1.0 a 2.0 s entre ciclos, padrão 1.0) e `LOG_LEVEL`.

Comandos do dia a dia (`make help` lista todos):

| Comando | O que faz |
|---|---|
| `make up` | Reconstrói as imagens e sobe os serviços em segundo plano |
| `make down` | Para os serviços e mantém os dados do banco |
| `make restart` | `down` seguido de `up` |
| `make logs` | Acompanha os logs (opcional: `SERVICE=mongo`) |
| `make status` | Mostra o estado dos serviços (`docker compose ps`) |
| `make simulate SCENARIO=overheat` | Reinicia o simulador com um cenário de alerta |
| `make test` / `make coverage` / `make integration` | Testes (veja [Testes e CI](#testes-e-ci)) |
| `make clean` | Remove caches e relatórios de cobertura |
| `make reset` | Apaga **todos** os dados do MongoDB (`docker compose down -v`), após confirmação; `FORCE=1` pula a pergunta |

Parar: `make down` (ou `docker compose down`). Zerar tudo, incluindo leituras e parâmetros gravados: `make reset`. Depois de um reset, o próximo `make up` semeia os parâmetros de novo a partir de `config/parameters.json`.

## Arquitetura

```mermaid
flowchart LR
  CFG[config/parameters.json<br/>somente semente] -.monta em /config.-> SIM
  CFG -.monta em /config.-> API
  SIM[Simulator<br/>Python] -->|insert_many readings| DB[(MongoDB<br/>readings, settings)]
  SIM -->|lê a cada 5 s| SET[settings<br/>documento parameters]
  DB --- SET
  DB -->|find / aggregate| API[API<br/>FastAPI]
  API -->|PUT/POST settings| SET
  API -->|REST + SSE + JWT| NGX[nginx]
  NGX --> UI[Dashboard<br/>React + TypeScript]
  SH[shared/<br/>sensors, alerts,<br/>transitions, parameters] -.importado por.-> SIM
  SH -.importado por.-> API
```

- **Simulator** (`simulator/`): a cada ciclo (1,0 a 2,0 s) avança um random walk por sensor e uma máquina de estados, classifica cada leitura (`NORMAL`, `WARNING`, `CRITICAL`) e grava os dez sensores (S01 a S10) na coleção `readings`.
- **MongoDB 7**: guarda `readings` (com índices em `{identifier, timestamp}` e `{level, timestamp}`) e `settings` (um documento `parameters`).
- **API** (`api/`): FastAPI que lê as leituras, agrega por minuto, lista alertas, transmite novas leituras por SSE e lê/grava o documento de parâmetros. Toda rota de dados exige JWT.
- **Dashboard** (`frontend/`): React + Vite + TypeScript, servido pelo nginx, que também faz proxy de `/api` (com buffering desligado em `/api/stream`).
- **`shared/`**: código comum copiado para as imagens do Simulator e da API: catálogo de sensores, regras de alerta, transições permitidas e validação dos parâmetros. Garante que o Simulator e a API usem exatamente as mesmas regras.

Alertas (em `shared/alerts.py`):

| Sensor | Regra | Nível |
|---|---|---|
| S01 temperatura | acima de 850 °C | `WARNING` |
| S02 pressão | acima de 200 bar | `CRITICAL` |
| S04 status da máquina | `FAILURE` | `WARNING` |
| S06 barreira de segurança | `false` | `CRITICAL` |
| S09 rotação | acima de 3200 RPM | `WARNING` |
| S10 reservatório | abaixo de 15 % | `WARNING` |
| S03, S05, S07, S08 | sem regra | `NORMAL` |

O status da máquina (S04) segue a máquina de estados `RUNNING ⇄ IDLE`, `RUNNING → FAILURE → MAINTENANCE → IDLE`.

## Decisões relevantes

- **SSE com polling de reserva.** O painel recebe leituras por SSE. Se o stream cair, faz polling de `/api/readings/latest` e tenta reabrir o stream.
- **JWT HS256.** O token expira em 60 minutos e fica em `sessionStorage`.
- **Parâmetros: arquivo como semente, banco como fonte única.** `config/parameters.json` semeia o documento `parameters` da coleção `settings` uma vez. Depois, só o banco vale.
- **Códigos em inglês, rótulos em português.** O painel traduz só na exibição.
- **Transições permitidas fixas no código.** Só as probabilidades são ajustáveis.

## Roteiro de demonstração

Antes de começar: `make up`, abra http://localhost:8080 e entre com `admin` / `admin`. Os cenários são combináveis (`SCENARIO=overheat,unsafe`) e foram calibrados para que cada alerta apareça em até 60 s a partir do modo normal. Para voltar ao normal: `make simulate SCENARIO=` (vazio).

`make simulate SCENARIO=<nome>` recria só o contêiner do simulador com `SCENARIO` definido, sem apagar dados. Os cenários válidos vêm do enum `Scenario` em `simulator/engine.py` e da CLI: `overheat`, `unsafe`, `overpressure`, `overspeed`, `drain`.

| # | Cenário | Como executar | O que aparece no dashboard |
|---|---|---|---|
| 1 | Operação normal | `make simulate SCENARIO=` (ou apenas `make up`) | Cartões dos 10 sensores atualizando a cada ~1 s, gauges de temperatura e pressão na faixa normal, status da máquina `Operando`, barreira de segurança ok, sem alertas. Os gráficos de histórico (temperatura, pressão, vibração, consumo, umidade, rotação e nível do reservatório, em qualquer combinação) e a tabela de leituras crescem. A tabela se atualiza sozinha enquanto não há filtro; ao preencher ou aplicar um filtro ela pausa ("Atualização pausada durante a pesquisa") e volta ao limpar os filtros. Ocasionalmente a máquina passa para `Aguardando`. |
| 2 | `overheat` | `make simulate SCENARIO=overheat` | Temperatura (S01) sobe até passar de 850 °C. O cartão do sensor passa a `Atenção`, o banner de alerta aparece e a leitura pode ser filtrada por nível na tabela de leituras. |
| 3 | `unsafe` | `make simulate SCENARIO=unsafe` | Barreira de segurança (S06) vira `false`. Alerta `Crítico` imediato no indicador de status e no banner. |
| 4 | `overpressure` | `make simulate SCENARIO=overpressure` | Pressão (S02) sobe acima de 200 bar. Alerta `Crítico` no gauge de pressão. |
| 5 | `overspeed` | `make simulate SCENARIO=overspeed` | Rotação (S09) passa de 3200 RPM (alerta `Atenção`). Por causa das correlações, temperatura, vibração e consumo (S01, S03, S07) também sobem. |
| 6 | `drain` | `make simulate SCENARIO=drain` | A bomba não liga e o reservatório (S10) esvazia até ficar abaixo de 15 %. Alerta `Atenção` no cartão e no banner. |

Também dá para rodar fora do Compose, com `python -m simulator --scenario overheat --scenario unsafe --interval 1.0` (opções em `simulator/src/simulator/cli.py`: `--scenario`, `--interval`, `--uri`, `--parameters`, `--seed`, `--cycles`).

**Estado `FAILURE`.** Não existe cenário de falha. Para demonstrá-lo, abra `/settings`, aba **Transições**, aumente a probabilidade `RUNNING → FAILURE` (por exemplo para 0,2, reduzindo `RUNNING → RUNNING` para que a linha continue somando 1) e salve. Em poucos segundos a máquina entra em `Falha` (alerta de atenção em S04) e a rotação vai a 0; depois segue para `Manutenção` e `Aguardando`. Use "Restaurar padrão" na aba para voltar ao normal.

Outras demonstrações úteis:

- **Falha do banco:** `docker compose stop mongo`. O painel mostra o banner de indisponibilidade e mantém os últimos dados; `docker compose start mongo` e ele se recupera sozinho.
- **API:** em http://localhost:8000/docs, use `POST /api/authentication/login`, depois "Authorize" com o token para testar os endpoints.

## Alterar probabilidades e parâmetros da simulação

Todos os ajustes da simulação ficam em oito seções, com os mesmos nomes no arquivo, nos endpoints `/api/settings/{section}` e nas abas da tela: `transitions`, `sensors`, `smoothing`, `correlation`, `rest`, `rotation`, `reservoir` e `scenarios`.

**1. Antes da primeira execução (semente):** edite `config/parameters.json`. O Compose monta o diretório `./config` em `/config` (somente leitura) no Simulator e na API. Na primeira vez que o Simulator conecta, o conteúdo do arquivo é gravado no MongoDB. Cada linha de `transitions` deve somar 1 (tolerância de 1e-6) e só aceita destinos permitidos:

```json
"transitions": {
  "RUNNING": {"RUNNING": 0.98, "IDLE": 0.018, "FAILURE": 0.002},
  "IDLE": {"IDLE": 0.80, "RUNNING": 0.20},
  "FAILURE": {"FAILURE": 0.85, "MAINTENANCE": 0.15},
  "MAINTENANCE": {"MAINTENANCE": 0.90, "IDLE": 0.10}
}
```

**2. Depois da semente (uso normal):** abra a página `/settings` do painel. Há uma aba por seção, cada uma com Salvar e Restaurar padrão próprios, aviso de alterações não salvas e validação por campo (faixa permitida, soma das linhas de transição, retas de correlação dentro da faixa do sensor). A aba **Cenários** mostra o tempo estimado até cada alerta. O Simulator aplica o novo valor em até 5 s, sem reiniciar. As mesmas operações existem na API: `GET/PUT /api/settings/{section}` e `POST /api/settings/{section}/reset`. Dados inválidos retornam `422` com o caminho do campo.

**3. Regras importantes:**

- Depois que o documento existe no banco, **alterar `config/parameters.json` não tem efeito sobre a simulação**. O arquivo só é relido pelo "Restaurar padrão" de uma seção (que regrava aquela seção com o conteúdo do arquivo).
- Para que uma nova edição do arquivo valha como semente, use `make reset` (apaga todos os dados, inclusive as leituras) e suba de novo com `make up`.
- Fica no código, e não é editável: faixa, unidade e tipo de cada sensor, limites de alerta e o conjunto de transições permitidas.

## Testes e CI

| Comando | Descrição |
|---|---|
| `make test` | pytest (em contêiner `python:3.12-slim`) e Vitest (em `node:22-alpine`) |
| `make test TESTS=shared` | Só um caminho do pytest (ex.: `shared`, `simulator/tests`, `api/tests`) |
| `make test TESTS=frontend` | Só os testes do frontend |
| `make coverage` | Igual a `test`, com cobertura (HTML em `htmlcov/` e `frontend/coverage/`) |
| `make integration` | Teste de integração com `docker compose` |

- **Testes com MongoDB.** Os testes marcados `mongo` (agregação com `$dateTrunc`) são ignorados sem um MongoDB. Para rodá-los: `make up` e então `make test TESTS=api/tests MONGO_TEST_URI=mongodb://localhost:27017`. Com `REQUIRE_MONGO=1`, eles falham em vez de serem ignorados (o CI usa isso).
- **Integração** (`tests/integration/test_compose.py`): sobe uma stack isolada (projeto `case-integration`, volume próprio e portas 18000, 18080 e 27018), confere que o Simulator grava leituras, para o MongoDB para ver a API responder 503 e o religa para ver a recuperação. Não interfere na stack de desenvolvimento, mas demora alguns minutos.
- **Tipos de teste:** testes de exemplo e testes baseados em propriedades (Hypothesis em Python, fast-check no frontend). Os testes do frontend usam Vitest e React Testing Library.
- **CI** (`.github/workflows/ci.yml`, em `push` e `pull_request`): `shared` (testes do módulo compartilhado), `simulator` (testes), `simulator-image` (build e `--help`), `frontend` (type check, build e testes), `frontend-image` (build e smoke test do nginx), `api` (testes com serviço MongoDB real e `REQUIRE_MONGO=1`) e `api-image` (build e smoke test de `/api/health`).

## Estrutura do projeto

```
api/            FastAPI: authentication, health, readings, alerts, stream, settings, db, schemas, config
  src/api/      código da aplicação
  tests/        testes da API
simulator/      Simulator: cli, engine, transitions, settings, writer
  src/simulator/
  tests/
shared/         sensors.py, alerts.py, transitions.py, parameters.py (e tests/)
config/         parameters.json (semente dos parâmetros da simulação)
frontend/       React + Vite + TypeScript
  src/          api/, hooks/, components/, pages/ (LoginPage, SettingsPage), utils/
  nginx.conf    servidor estático e proxy de /api
tests/integration/   teste de integração com docker compose
.github/workflows/ci.yml
docker-compose.yml, Makefile, .env.example, pyproject.toml, requirements-dev.txt
```

## Endpoints da API

Documentação interativa em http://localhost:8000/docs. Todos exigem `Authorization: Bearer <token>`, exceto login e saúde.

| Método e rota | Descrição |
|---|---|
| `POST /api/authentication/login` | Retorna `access_token`, `token_type` e `expires_in`; `401` para credenciais inválidas |
| `GET /api/health` | `{api, database}`; público; responde 200 mesmo sem banco |
| `GET /api/readings` | Filtros `sensor`, `from`, `to`, `limit` (1 a 1000, padrão 100); mais recentes primeiro |
| `GET /api/readings/latest` | Última leitura de cada sensor |
| `GET /api/readings/aggregate` | Média por minuto de um sensor numérico (`sensor`, `from`, `to`, `limit` até 1440 minutos, padrão 60) |
| `GET /api/alerts` | Leituras `WARNING`/`CRITICAL`; filtros `level`, `from`, `to`, `limit` |
| `GET /api/stream` | SSE: eventos `snapshot`, `reading` e `error` |
| `GET /api/settings` | Todas as seções de parâmetros |
| `GET /api/settings/schema` | Metadados (rótulo, unidade, limites) de cada campo |
| `GET /api/settings/{section}` | Uma seção |
| `PUT /api/settings/{section}` | Valida e grava uma seção (`422` com o caminho do campo se inválida) |
| `POST /api/settings/{section}/reset` | Regrava a seção com o conteúdo de `config/parameters.json` |

Erros comuns: `401` sem token válido, `422` para parâmetros inválidos, `404` para seção desconhecida e `503` com `Banco de dados indisponível` quando o MongoDB está fora.

## Limitações conhecidas

- **Um único usuário.** Não há cadastro, papéis nem revogação de token.
- **Credenciais de desenvolvimento por padrão.** Sem `.env`, valem `admin`/`admin` e um `JWT_SECRET` público.
- **Sem HTTPS.** O nginx serve só HTTP.
- **Limites de alerta duplicados no frontend.** `ALERT_LIMITS` repete os valores de `shared/alerts.py`.
- **Escalabilidade limitada.** Um worker e uma consulta por segundo por conexão SSE. Serve para a demonstração.
