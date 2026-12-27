# CODEREVEAL

Helps developers understand unfamiliar repositories. The code and the relationships extracted from
it are the evidence; AI only interprets them.

**Status:** Stage 6 done. Connect a public GitHub repository, scan it at a pinned commit, then
browse its files, search functions, classes, components and types, and follow what calls, imports,
extends or handles what, each link with its source line, for Python and JavaScript/TypeScript. The
overview shows the whole system as one 3D picture with a guided tour. The
architecture map shows the applications, layers and outside systems, and opens down to files. The
execution flows follow a route through its calls, and the impact analyzer shows what a change can
reach. With an API key, an AI model explains code and answers questions, with links to the lines it
used, and plays how a feature works step by step; without one, everything else still works.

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
`GITHUB_TOKEN` raises GitHub's limit from 60 to 5,000 requests an hour; a scan uses about 5. Setting
`GROQ_API_KEY` turns the AI model on.

## Check it

```shell
cd backend
uv run pytest        # needs Postgres running; uses its own codeintel_test database
uv run ruff check .
cd ../frontend
npm run lint
npm test
npm run build
npm run e2e          # browser tests in Chrome; set BROWSER=msedge to use Edge
```

The browser tests start their own API on port 8011 with a separate `codeintel_e2e` database, a made-up
repository and a stand-in for the AI, so they touch neither your scans nor your AI limit. GitHub
Actions runs all of this on every push to `main` and on pull requests (`.github/workflows/ci.yml`).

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
them: `DEFINES`, `CONTAINS`, `IMPORTS`, `CALLS`, `RENDERS`, `USES`, `INHERITS`, `ROUTES_TO` and
`REQUESTS`.

A link is made only when the code says what the target is: a definition in scope, an import followed
through re-exports, or a variable whose type is written down or that was just created with `new X()`
or `X()`. A method is never matched by its name alone. Every call ends up in one of three groups:

- **resolved**: linked to a definition, with the source line, the rule used and a confidence. The
  confidence ranks rules by how direct their evidence is; it is not a measured probability.
- **external**: goes to a package or built-in outside the repository. This includes values that came
  from one, such as `db.query(User).first()` or React's `setName`, and methods of lists and strings.
  If the repository has a function of the same name, the call stays unresolved instead.
- **unresolved**: the source alone does not say, and the reason is stored.

Routes get their full paths, including prefixes from `include_router`, `app.use`, Django's `include`
and so on. A path is marked incomplete when part of it is only known at run time.

`REQUESTS` links JavaScript to a route of the same repository by comparing URL text, in `fetch`,
`axios`, `client.get("/x")` and generated clients. It is never certain, and only made when exactly one
route fits. Requests sent through a wrapper of the project's own, such as `request("/x")`, are missed.

In CommonJS files, `module.exports`, `exports.x`, `require("./x")` and methods added to an exported
object (`app.start = function () { this.configure() }`) are followed too.

Not linked: callbacks received as parameters, values returned by functions without a stated class,
methods of interfaces and object types, and constants that hold a function made by another call, such
as `memo(Page)` or `throttle(save)`: these count as external or unresolved.

| Endpoint (under `/api/v1`) | Gives |
|---|---|
| `GET /nodes/{id}/relationships` | links into and out of a file, symbol or route, grouped by type |
| `GET /symbols/{id}/relationships` | the same, for symbols |
| `GET /nodes/{id}/neighborhood` | everything within `depth` links (at most 5), up to `limit` nodes |

## The architecture map

`backend/app/architecture` works the map out from a completed scan and keeps recent ones in memory.

- **Applications** are folders with a `package.json`, `pyproject.toml`, `requirements.txt` or similar.
- **Layers** (frontend, backend, data, infrastructure, tests) are decided file by file, strongest
  signal first: declared routes, stored models, components, imported packages, and last the packages
  the application lists. Each decision keeps its reason and line. Files without a signal stay
  unclassified; libraries often do.
- **Outside systems** such as PostgreSQL come from imported clients, listed dependencies and compose
  images. The lists of known packages are in `classify.py`.
- A group shows its 39 most connected members and sums up the rest in one box. Search brings any file
  onto the map.
- The page draws it with [ELK](https://github.com/kieler/elkjs) in a web worker: from left to right,
  with right-angled arrows that go around the boxes. Links in both directions share one arrow; every
  other link has its own, with its own place on the side of a box, which grows to make room. The look
  follows the diagrams of [Archify](https://github.com/tt-a1i/archify); none of its code is used.
- Lines that meet at a box get different colours, out of 11; with more lines than that, colours repeat.
  The kind of link shows in the stroke: thick for requests, dotted for outside systems, dashed for
  imports. Light runs along each line from the code that depends to what it depends on. **Moving
  lines** turns it off, and it stays off for people whose system asks for less motion.
- Boxes can be dragged, open groups by their title; dragging anywhere else moves the view; **Start view** puts them back.
- The code explorer colours code with [lowlight](https://github.com/wooorm/lowlight), loaded only
  there; files over 300,000 characters stay plain.
- Documents, settings and data files are not on the map. Database reads and writes are not told apart.

| Endpoint (under `/api/v1/analyses/{id}`) | Gives |
|---|---|
| `GET /architecture` | the boxes and links on screen; repeat `open` to open groups, `focus` for a file |
| `GET /architecture/details?id=` | why a box is there and its most connected files |
| `GET /architecture/evidence?source=&target=` | the lines of code behind a link |
| `GET /architecture/search?q=` | files, definitions and routes by name |

## Impact, flows and the assistant

| Endpoint (under `/api/v1`) | Gives |
|---|---|
| `GET /nodes/{id}/impact?depth=` | everything that depends on a file, definition or route, with its distance, the link that leads there and whether that is certain |
| `GET /analyses/{id}/packages` | outside packages by the number of files that import them |
| `GET /analyses/{id}/activity` | what a running scan has read so far |

- **Impact** walks the stored links backwards, up to 8 steps. A place is *possible* rather than
  certain when a weak link leads there, or when a file is imported without knowing which part of it
  is used. Module-level uses in the same file count too.
- **Flows** follow calls forwards in the order they are written. Branches and loops are not worked
  out, and calls that the source does not settle are shown as not followed.
- **Without AI**, the assistant and the explanations look names, links and lines up in the scan and
  fill in sentences. The assistant does the same when the AI fails or its limit is reached.
- The example on the start page is a stored scan of `fastapi/full-stack-fastapi-template` at `7578e89`
  (`frontend/src/sample.json`).

## AI explanations and answers

`backend/app/ai` is the only code that uses a language model: `openai/gpt-oss-120b` on Groq by default.
`AI_BASE_URL` and `AI_MODEL` choose another service with the same API and strict JSON schemas.

1. `evidence.py` picks numbered pieces of code and facts from the graph. Explanations take the code,
   its callers and what it calls; impact takes the analyzer's result; questions look for names first,
   then for words in names, descriptions, paths and source, and follow the links of the best matches.
2. `provider.py` sends them, at most about 12,500 characters, and asks for a fixed JSON format.
3. `answers.py` drops every statement about the code that cites no evidence, cites lines the model
   was not shown, uses a name that is not in the evidence, or names nothing that its source
   mentions. The page says how many were dropped.

**Explain this system**, on the overview, writes what the product is for, what each part does, why the parts are
connected, and its 4 to 8 main features. The parts and links are not the model's: `architecture/parts.py` sums up the
map as pages, servers and outside services, without AI, and `tour.py` lets the model write about those only. A text that
names code it was not shown is dropped. A feature opens its execution flow, which asks the AI. If a frontend shows no
request that the scan can read, its link to the backend is a guess and says "possibly".

**Ask how a feature works**, on the page of execution flows, traces a feature as 5 to 8 steps and plays them
in a 3D scene, drawn with [three.js](https://threejs.org). It grows as a graph: each step
comes out of the one that leads to it, over a connection with square corners, so one step can lead to several.
Earlier steps shrink but stay connected, and a click brings one back. The explanation can be hidden, stretched by
its edge, or shown with the diagram on the full screen. At its foot, questions about the flow are answered from the
code of its steps, most of all the one on show, and what else fits.
Beside it stand the function of the step, its
route, what it receives and returns, and its code. `for_flow` starts at the best matches and follows links both ways, so
a question about a page also finds its API route and what that calls. The model writes the steps; the graph
decides how each is linked to an earlier one. That is shown with the code of the step.

The architecture page has a chat beside the map; a chosen box or arrow is what the next question is about. Without
an AI key, the panel shows the facts about it instead. The model gets the boxes and arrows on screen, what is picked and
the code found for the question. The boxes its answer names light up on the map in that order.

- **These checks catch invented sources and names, not every misreading.** The links are there to check.
- Nothing is sent until someone presses an AI button, or asks the assistant with **Answer with AI** on.
- Repository text is marked as data that must not be obeyed, and known secret patterns are removed
  from the evidence and the question once more. The model has no tools, so it can only write text.
- Answers are kept by commit, evidence, question, instructions and model. Asking again, or scanning
  the same commit again, costs nothing. They are deleted with the repository.
- Groq's free plan allowed 8,000 tokens a minute and 100 requests a day in December 2026, so about one
  or two new answers a minute. Groq may keep requests for up to 30 days to look into errors and abuse;
  its console has a switch against that.

| Endpoint (under `/api/v1`) | Gives |
|---|---|
| `GET /ai` | whether a model is connected, and which |
| `GET /nodes/{id}/explanation?about=code` | a kept explanation or null; `about=impact` for the risk of a change |
| `POST /nodes/{id}/explanation?about=code` | the kept explanation, or a new one |
| `GET /analyses/{id}/system` | the parts of the system, their links, the files to read first, and the kept text or null |
| `POST /analyses/{id}/system` | the same with the text, written if there is none yet |
| `POST /analyses/{id}/questions` | an answer to `question` |
| `POST /analyses/{id}/architecture/questions` | an answer about the map as it is on screen, with the boxes it is about |
| `POST /analyses/{id}/walkthrough` | how the feature in `question` works, as steps with their code |
| `POST /analyses/{id}/walkthrough/questions` | an answer about the steps of a flow |

## Panes

Every pane has an edge to drag, as in an editor: the sidebar, the file tree, the list of flows and the panel on the
right of each page. Dragged shut or closed with the arrow that is always on its edge, a pane hides; the arrow brings it back. A
double-click restores the usual size, and the arrow keys work too. Sizes are kept in the browser for each page.
On screens up to 900 pixels wide the panes lie below each other instead (1,000 on the overview).

## Third-party code in the frontend

`frontend/src/vendor` holds copies with their licenses: `DotGrid` and `LatticeLoader` from
[React Bits](https://reactbits.dev) (MIT with the Commons Clause: fine inside an application, not to
be sold or passed on as components), and the drawing effect from
[transitions.dev](https://transitions.dev). Icons are [Lucide](https://lucide.dev) (ISC) and the
typeface is [Geist](https://vercel.com/font) (OFL).

## Differences from the blueprint

- Questions find code by words and graph links, not by embeddings: Groq offers no embedding model.
  Words with no counterpart in the code are missed. Folders are explained through questions only.
- AI endpoints have no limit of their own for each user yet; the model service's limit applies.
- Impact analysis treats dependencies as context (**What it relies on**), separate from affected callers.
- The two newest completed scans of each branch are kept (`KEPT_SCANS`). Older ones are deleted when a scan finishes,
  and links to their files stop working. AI answers stay.
- `files` has no `workspace_id` yet; access is checked through its run and repository.
- The graph uses a general `nodes` table. Unresolved references stay with the calls and imports.
- Source text is stored per scan after secret redaction. Redaction matches known patterns: token
  formats, quoted values in code, and bare ones in settings files, which code never has. Passphrases with spaces and
  secrets under ordinary names are missed, so treat it as a safety net, not a guarantee.

The Docker project and the database keep their first names, `codebase-intelligence` and `codeintel`, so
existing scans stay available.

## Current limits

- **There is no sign-in.** Everyone is one local user, so the API refuses to work unless
  `ENVIRONMENT=development`. Do not expose it to a network.
- Public github.com repositories only. Submodules and Git LFS files are not followed.
- Defaults: 1 MB per file, 200 MB of source, 20,000 files, 10 minutes per scan. GitHub cannot list
  very large repositories such as `torvalds/linux`, so those fail with an explanation.
- Folders named `build`, `dist` or `vendor` are always ignored, even if they hold real source.
