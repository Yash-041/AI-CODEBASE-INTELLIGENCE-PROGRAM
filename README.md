# AI Codebase Intelligence Platform

Helps developers understand unfamiliar repositories. The code and the relationships extracted from
it are the evidence; AI only interprets them.

**Status:** Stage 4 done. Connect a public GitHub repository, scan it at a pinned commit, then
browse its files, search functions, classes, components and types, and follow what calls, imports,
extends or handles what, each link with its source line, for Python and JavaScript/TypeScript. The
architecture view and AI come later.

## Run it

Needs Docker, [uv](https://docs.astral.sh/uv/) and Node 22+. uv installs Python 3.14 if it is missing; the parser can
only read syntax its own Python version supports, so keep that version current.

```shell
docker compose up -d --wait
cd backend
uv sync
uv run alembic upgrade head
cd ../frontend
npm install
```

Then start each of these in its own terminal:

```shell
cd backend   # API: http://127.0.0.1:8010/docs
uv run uvicorn app.main:app --host 127.0.0.1 --port 8010 --reload
```

```shell
cd backend   # worker; restart it after changing backend code
uv run dramatiq app.worker --processes 1 --threads 2
```

```shell
cd frontend  # app: http://127.0.0.1:5180
npm run dev
```

Settings have working defaults. To change them, copy `.env.example` to `.env`. Setting
`GITHUB_TOKEN` raises GitHub's limit from 60 to 5,000 requests an hour; a scan uses about 5.

## Check it

```shell
cd backend
uv run pytest        # needs Postgres running; uses its own codeintel_test database
uv run ruff check .
cd ../frontend
npm run lint
npm run build
```

## How a scan works

1. The API resolves the ref to a commit SHA, saves a run and queues a job.
2. The worker lists the commit's files through GitHub's tree API and applies the rules in
   `backend/app/services/rules.py`. Repositories over the limits stop here, before any download.
3. It downloads one archive of that commit and reads it as a stream. Nothing is unpacked to disk
   and repository code is never run.
4. For each file it hides likely credentials, parses the cleaned text, and saves both in batches.
   Partial results of failed or cancelled scans are deleted and never shown.
5. It links calls, imports, base classes and route handlers to their definitions.
6. It marks the run completed, which makes the results visible.

## What the parsers record

| | Python | JavaScript / TypeScript |
|---|---|---|
| Built on | Python's `ast` | Tree-sitter |
| Definitions | classes, functions, methods | also interfaces, types, enums, namespaces; React components are marked |
| Module links | imports | imports, `require`, dynamic `import()`, exports and re-exports |
| Uses | calls | calls, `new`, and rendered components |
| Routes | FastAPI, Flask, Django | Express, Fastify, Hono, Koa Router, NestJS, Next.js |

Everything has line numbers. The golden tests in `backend/tests/test_*_parser.py` show exact output.

- Calls are stored as written (`self.repo.find`), next to what they were linked to.
- Functions without a name are not listed; their calls belong to the nearest named function.
- A route on a router defined in another file has an unknown framework.
- Routes registered other ways, such as `add_api_route`, are not detected.
- Code inside `.vue` and `.svelte` files is not parsed.
- JavaScript with a syntax error is marked partly parsed, and the rest of the file is kept.
- Python with a syntax error, including Python 2 code, is reported with the line and still shown.

Every skipped file is recorded with a reason. An ignored folder is one entry with a file count.

## How calls and imports are linked

`backend/app/graph` builds nodes (files, symbols, routes, outside packages) and typed links between
them: `DEFINES`, `CONTAINS`, `IMPORTS`, `CALLS`, `RENDERS`, `USES`, `INHERITS` and `ROUTES_TO`.

A link is made only when the code says what the target is: a definition in scope, an import followed
through re-exports, or a variable whose type is written down or that was just created with `new X()`
or `X()`. A method is never matched by its name alone. Every call ends up in one of three groups:

- **resolved**: linked to a definition, with the source line, the rule used and a confidence. The
  confidence ranks rules by how direct their evidence is; it is not a measured probability.
- **external**: goes to a package or built-in outside the repository.
- **unresolved**: the source alone does not say, and the reason is stored.

Routes get their full paths, including prefixes from `include_router`, `app.use`, Django's `include`
and so on. A path is marked incomplete when part of it is only known at run time.

Not linked: callbacks received as parameters, values returned by functions without a stated class,
methods of interfaces and object types, and constants that hold a function made by another call, such
as `memo(Page)` or `throttle(save)`.

| Endpoint (under `/api/v1`) | Gives |
|---|---|
| `GET /nodes/{id}/relationships` | links into and out of a file, symbol or route, grouped by type |
| `GET /symbols/{id}/relationships` | the same, for symbols |
| `GET /nodes/{id}/neighborhood` | everything within `depth` links (at most 5), up to `limit` nodes |

## Differences from the blueprint

- Impact analysis will treat dependencies as context, separate from affected callers.
- `files` has no `workspace_id` yet; access is checked through its run and repository.
- The graph uses a general `nodes` table. Unresolved references stay with the calls and imports.
- Source text is stored per scan after secret redaction. Redaction matches known patterns, so treat
  it as a safety net, not a guarantee.

## Current limits

- **There is no sign-in.** Everyone is one local user, so the API refuses to work unless
  `ENVIRONMENT=development`. Do not expose it to a network.
- Public github.com repositories only. Submodules and Git LFS files are not followed.
- Defaults: 1 MB per file, 200 MB of source, 20,000 files, 10 minutes per scan. GitHub cannot list
  very large repositories such as `torvalds/linux`, so those fail with an explanation.
- Folders named `build`, `dist` or `vendor` are always ignored, even if they hold real source.
