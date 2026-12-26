# AI Codebase Intelligence Platform

Helps developers understand unfamiliar repositories. The code and the relationships extracted from
it are the evidence; AI only interprets them.

**Status:** Stage 3 done. Connect a public GitHub repository, scan it at a pinned commit, then
browse its files, search functions, classes, components and types, and see routes, imports, exports
and calls with their source lines, for Python and JavaScript/TypeScript. The graph and AI come later.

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
5. It marks the run completed, which makes the results visible.

## What the parsers record

| | Python | JavaScript / TypeScript |
|---|---|---|
| Built on | Python's `ast` | Tree-sitter |
| Definitions | classes, functions, methods | also interfaces, types, enums, namespaces; React components are marked |
| Module links | imports | imports, `require`, dynamic `import()`, exports and re-exports |
| Uses | calls | calls, `new`, and rendered components |
| Routes | FastAPI, Flask, Django | Express, Fastify, Hono, Koa Router, NestJS, Next.js |

Everything has line numbers. The golden tests in `backend/tests/test_*_parser.py` show exact output.

- Calls are stored as written (`self.repo.find`). Linking them to definitions is the graph's job.
- Functions without a name are not listed; their calls belong to the nearest named function.
- A route on a router defined in another file has an unknown framework. Prefixes added where a router
  is mounted (`include_router`, `app.use`, Django's `include`) are not applied yet.
- Routes registered other ways, such as `add_api_route`, are not detected.
- Code inside `.vue` and `.svelte` files is not parsed.
- JavaScript with a syntax error is marked partly parsed, and the rest of the file is kept.
- Python with a syntax error, including Python 2 code, is reported with the line and still shown.

Every skipped file is recorded with a reason. An ignored folder is one entry with a file count.

## Differences from the blueprint

- Impact analysis will treat dependencies as context, separate from affected callers.
- `files` has no `workspace_id` yet; access is checked through its run and repository.
- The graph will use a general `nodes` table, with unresolved references stored separately (Stage 4).
- Source text is stored per scan after secret redaction. Redaction matches known patterns, so treat
  it as a safety net, not a guarantee.

## Current limits

- **There is no sign-in.** Everyone is one local user, so the API refuses to work unless
  `ENVIRONMENT=development`. Do not expose it to a network.
- Public github.com repositories only. Submodules and Git LFS files are not followed.
- Defaults: 1 MB per file, 200 MB of source, 20,000 files, 10 minutes per scan. GitHub cannot list
  very large repositories such as `torvalds/linux`, so those fail with an explanation.
- Folders named `build`, `dist` or `vendor` are always ignored, even if they hold real source.
