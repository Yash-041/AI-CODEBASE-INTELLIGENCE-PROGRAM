"""Decides which application and layer each file belongs to, and says why.

Folder names alone are not trusted. Every decision keeps the signal behind it, and code without a
signal stays unclassified.
"""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from uuid import UUID

from app.graph.modules import read_json

LAYERS = ("frontend", "backend", "data", "infrastructure", "tests", "other")

UI_PACKAGES = set(
    "react react-dom react-native preact vue svelte solid-js @angular/core next nuxt gatsby astro "
    "lit jquery @remix-run/react @sveltejs/kit streamlit gradio".split()
)
SERVER_PACKAGES = set(
    "fastapi starlette flask django djangorestframework rest_framework aiohttp tornado sanic "
    "litestar bottle falcon uvicorn gunicorn celery dramatiq express fastify koa hono @hapi/hapi "
    "@nestjs/core @nestjs/common @koa/router apollo-server @apollo/server".split()
)
# Import name -> what people call it. Shown as "built with".
FRAMEWORKS = {
    "react": "React", "next": "Next.js", "vue": "Vue", "nuxt": "Nuxt", "svelte": "Svelte",
    "@sveltejs/kit": "SvelteKit", "@angular/core": "Angular", "astro": "Astro",
    "solid-js": "Solid", "react-native": "React Native", "vite": "Vite",
    "tailwindcss": "Tailwind CSS", "streamlit": "Streamlit", "gradio": "Gradio",
    "fastapi": "FastAPI", "flask": "Flask", "django": "Django", "aiohttp": "aiohttp",
    "express": "Express", "fastify": "Fastify", "koa": "Koa", "hono": "Hono",
    "@nestjs/core": "NestJS", "celery": "Celery", "dramatiq": "Dramatiq",
    "sqlalchemy": "SQLAlchemy", "sqlmodel": "SQLModel", "alembic": "Alembic",
    "@prisma/client": "Prisma", "typeorm": "TypeORM", "drizzle-orm": "Drizzle",
    "mongoose": "Mongoose", "pydantic": "Pydantic", "pytest": "pytest", "vitest": "Vitest",
    "jest": "Jest", "@playwright/test": "Playwright", "torch": "PyTorch",
    "tensorflow": "TensorFlow", "sklearn": "scikit-learn",
}  # fmt: skip
# Package -> base classes, decorators or calls that define stored data.
MODEL_BASES = {
    "django": {"Model"},
    "sqlalchemy": {"Base", "DeclarativeBase", "MappedAsDataclass"},
    "flask_sqlalchemy": {"Model"},
    "sqlmodel": {"SQLModel"},
    "peewee": {"Model"},
    "tortoise": {"Model"},
    "mongoengine": {"Document", "EmbeddedDocument"},
    "beanie": {"Document"},
}
MODEL_DECORATORS = {
    "typeorm": "Entity", "@nestjs/mongoose": "Schema", "@mikro-orm/core": "Entity",
    "sequelize-typescript": "Table",
}  # fmt: skip
DATA_PACKAGES = set(
    "sqlalchemy sqlmodel psycopg psycopg2 asyncpg pymysql pymongo motor mongoengine beanie peewee "
    "tortoise alembic redis aioredis pg mysql mysql2 mongodb mongoose ioredis typeorm sequelize "
    "knex drizzle-orm @prisma/client better-sqlite3".split()
)

# Package or container image -> what runs outside the code.
SERVICES = {
    name: (label, kind)
    for kind, label, names in (
        ("database", "PostgreSQL", "psycopg psycopg2 psycopg2-binary asyncpg pg postgres pgvector "
                                   "postgis @neondatabase/serverless pg-promise"),
        ("database", "MySQL", "pymysql mysqlclient mysql mysql2 aiomysql mariadb"),
        ("database", "MongoDB", "pymongo motor mongoengine beanie mongodb mongoose mongo"),
        ("database", "SQLite", "better-sqlite3 sqlite3 aiosqlite"),
        ("database", "Redis", "redis aioredis ioredis @redis/client valkey"),
        ("database", "Elasticsearch", "elasticsearch @elastic/elasticsearch"),
        ("database", "ChromaDB", "chromadb"),
        ("database", "Pinecone", "pinecone pinecone-client @pinecone-database/pinecone"),
        ("database", "Qdrant", "qdrant-client qdrant_client @qdrant/js-client-rest qdrant"),
        ("queue", "Celery tasks", "celery"),
        ("queue", "Dramatiq tasks", "dramatiq"),
        ("queue", "BullMQ jobs", "bull bullmq"),
        ("queue", "RabbitMQ", "pika aio-pika aio_pika amqplib rabbitmq"),
        ("queue", "Kafka", "kafka kafka-python confluent_kafka confluent-kafka aiokafka kafkajs"),
        ("service", "Supabase", "supabase @supabase/supabase-js"),
        ("service", "Firebase", "firebase firebase-admin firebase_admin"),
        ("service", "AWS", "boto3 aioboto3 aws-sdk"),
        ("service", "Stripe", "stripe @stripe/stripe-js"),
        ("service", "OpenAI", "openai langchain_openai langchain-openai"),
        ("service", "Anthropic", "anthropic @anthropic-ai/sdk"),
        ("service", "Google Gemini", "google-generativeai google-genai @google/genai "
                                     "@google/generative-ai"),
        ("service", "Groq", "groq groq-sdk langchain_groq langchain-groq"),
        ("service", "Sentry", "sentry-sdk sentry_sdk @sentry/node @sentry/react @sentry/browser "
                              "@sentry/nextjs"),
        ("service", "Twilio", "twilio"),
        ("service", "SendGrid", "sendgrid @sendgrid/mail"),
        ("service", "Resend", "resend"),
        ("service", "Email server", "smtplib aiosmtplib nodemailer fastapi_mail fastapi-mail"),
        ("service", "Cloudinary", "cloudinary"),
        ("service", "MinIO", "minio"),
    )
    for name in names.split()
}  # fmt: skip

TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|__mocks__|e2e|cypress|playwright|specs?)/|(^|/)(test_[^/]*|conftest)\.py$"
    r"|_test\.(py|[jt]sx?)$|\.(test|spec|e2e-spec)\.[cm]?[jt]sx?$",
    re.IGNORECASE,
)
INFRASTRUCTURE_PATH = re.compile(
    r"(^|/)(dockerfile[^/]*|[^/]*\.dockerfile|(docker-)?compose[^/]*\.ya?ml|nginx[^/]*\.conf|"
    r"procfile|jenkinsfile|vercel\.json|netlify\.toml|render\.yaml|fly\.toml|railway\.json|"
    r"cloudbuild\.ya?ml|serverless\.ya?ml|\.gitlab-ci\.yml|chart\.ya?ml)$"
    r"|(^|/)(\.github/workflows|\.circleci|k8s|kubernetes|helm|terraform|ansible)/[^/].*"
    r"\.(ya?ml|tf|json|tpl)$|\.tf$",
    re.IGNORECASE,
)
DATA_PATH = re.compile(
    r"(^|/)(models?|entities|db|database|repositor(y|ies)|crud|dao|stores?|persistence)(/|\.\w+$)",
    re.IGNORECASE,
)
MIGRATION_PATH = re.compile(r"(^|/)(migrations|alembic)/.*\.(py|sql|[jt]s)$", re.IGNORECASE)
MANIFEST_NAMES = {
    "package.json", "pyproject.toml", "requirements.txt", "setup.py", "pipfile", "manage.py",
}  # fmt: skip
COMPOSE_NAME = re.compile(r"^(docker-)?compose[^/]*\.ya?ml$", re.IGNORECASE)
COMPOSE_IMAGE = re.compile(r"^\s*image:\s*[\"']?(?:[\w.-]+/)*([\w-]+)", re.MULTILINE)
REQUIREMENT = re.compile(r"^\s*([A-Za-z0-9][\w.-]*)")
# Other files that parsers do not read but that belong on the map.
UI_LANGUAGES = {"Vue", "Svelte", "HTML", "CSS", "SCSS", "Sass", "Less"}
SOURCE_LANGUAGES = {
    "Python", "JavaScript", "TypeScript", "SQL", "Shell", "GraphQL", "Java", "Kotlin", "Scala",
    "Go", "Rust", "C", "C++", "C#", "PHP", "Ruby", "Swift", "Dart", "Lua", "R", "Elixir",
} | UI_LANGUAGES  # fmt: skip


@dataclass(frozen=True)
class Signal:
    rule: str
    detail: str = ""
    line: int | None = None


@dataclass(eq=False)
class FileInfo:
    id: UUID
    path: str
    language: str | None
    lines: int
    symbols: int = 0
    app: str = ""
    layer: str = "other"
    confidence: float = 0.0
    signal: Signal | None = None
    # What the scan found in the file.
    packages: dict[str, int] = field(default_factory=dict)  # outside package -> line
    route: tuple[str, int, int] | None = None  # framework, first line, count
    component: tuple[str, int] | None = None
    classes: list[tuple[str, int, dict]] = field(default_factory=list)

    @property
    def name(self) -> str:
        return PurePosixPath(self.path).name


@dataclass
class App:
    path: str  # "" for the repository root
    manifests: dict[UUID, str] = field(default_factory=dict)  # file id -> path
    packages: dict[str, tuple[UUID, int]] = field(default_factory=dict)  # name -> where listed
    layer: str | None = None  # when the listed packages point to only one
    layer_package: str = ""


def is_test(path: str) -> bool:
    return bool(TEST_PATH.search(path))


def on_the_map(path: str, language: str | None) -> bool:
    return language in SOURCE_LANGUAGES or bool(INFRASTRUCTURE_PATH.search(path))


# ---- applications


def _dependency_names(name: str, text: str) -> list[str] | None:
    """Packages a manifest lists, or None when the file does not describe an application."""
    if name == "package.json":
        data = read_json(text)
        if not data.keys() & {"name", "dependencies", "devDependencies", "scripts"}:
            return None
        found: list[str] = []
        for key in ("dependencies", "peerDependencies"):
            if isinstance(data.get(key), dict):
                found += data[key]
        return found
    if name in ("pyproject.toml", "pipfile"):
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            return []
        project = data.get("project") or {}
        poetry = (data.get("tool") or {}).get("poetry") or {}
        listed = project.get("dependencies") if isinstance(project, dict) else None
        lines = [d for d in listed or () if isinstance(d, str)]
        for table in (poetry.get("dependencies"), data.get("packages")):
            lines += table if isinstance(table, dict) else ()
        if name == "pyproject.toml" and not project and not poetry:
            return None  # only tool settings
    elif name == "requirements.txt":
        lines = text.splitlines()
    else:
        return []
    return [m[1].lower() for line in lines if (m := REQUIREMENT.match(line))]


def find_apps(manifests: list[tuple[UUID, str, str]]) -> dict[str, App]:
    """Applications by folder. `manifests` holds id, path and text."""
    apps: dict[str, App] = {}
    for file_id, path, text in sorted(manifests, key=lambda m: m[1]):
        folder, _, name = path.rpartition("/")
        name = name.lower()
        if name not in MANIFEST_NAMES or is_test(path):
            continue
        names = _dependency_names(name, text)
        if names is None:
            continue
        app = apps.setdefault(folder, App(folder))
        app.manifests[file_id] = path
        for package in names:
            at = text.lower().find(package.lower())
            app.packages.setdefault(package, (file_id, text.count("\n", 0, max(at, 0)) + 1))
        if name == "manage.py":
            app.packages.setdefault("django", (file_id, 1))
    for app in apps.values():
        ui = [p for p in app.packages if p in UI_PACKAGES]
        server = [p for p in app.packages if p in SERVER_PACKAGES]
        if bool(ui) != bool(server):
            app.layer = "frontend" if ui else "backend"
            app.layer_package = (ui or server)[0]
    return apps


def app_of(path: str, apps: dict[str, App]) -> str:
    folder = path.rpartition("/")[0]
    while folder and folder not in apps:
        folder = folder.rpartition("/")[0]
    return folder


def compose_images(text: str) -> list[tuple[str, int]]:
    return [
        (m[1].lower(), text.count("\n", 0, m.start(1)) + 1) for m in COMPOSE_IMAGE.finditer(text)
    ]


# ---- layers


def _model(file: FileInfo) -> Signal | None:
    for name, line, details in file.classes:
        bases = {base.partition("[")[0].rpartition(".")[2] for base in details.get("bases", ())}
        for package, known in MODEL_BASES.items():
            if package in file.packages and bases & known:
                return Signal("defines_model", name, line)
        decorators = {d.partition("(")[0] for d in details.get("decorators", ())}
        for package, decorator in MODEL_DECORATORS.items():
            if package in file.packages and decorator in decorators:
                return Signal("defines_model", name, line)
    return None


def _first(file: FileInfo, packages: set[str]) -> Signal | None:
    found = [(line, name) for name, line in file.packages.items() if name in packages]
    return Signal("imports_package", min(found)[1], min(found)[0]) if found else None


def classify(file: FileInfo, app: App | None) -> tuple[str, float, Signal | None]:
    """Layer, confidence and the signal that decided. The strongest kind of signal comes first."""
    if TEST_PATH.search(file.path):
        return "tests", 0.95, Signal("test_path")
    if INFRASTRUCTURE_PATH.search(file.path):
        return "infrastructure", 0.95, Signal("infrastructure_file")
    if MIGRATION_PATH.search(file.path) or file.language == "SQL":
        return "data", 0.9, Signal("migration_file" if file.language != "SQL" else "sql_file")
    if file.route:
        framework, line, count = file.route
        return "backend", 0.95, Signal("declares_routes", f"{count} ({framework})", line)
    if model := _model(file):
        return "data", 0.9, model
    if file.component:
        return "frontend", 0.9, Signal("defines_component", *file.component)
    if file.language in UI_LANGUAGES:
        return "frontend", 0.8, Signal("ui_language", file.language or "")
    if signal := _first(file, UI_PACKAGES):
        return "frontend", 0.85, signal
    if signal := _first(file, SERVER_PACKAGES):
        return "backend", 0.85, signal
    if signal := _first(file, DATA_PACKAGES):
        # In a server, code that only uses the database is logic; the data layer describes it.
        if app and app.layer == "backend" and not DATA_PATH.search(file.path):
            return "backend", 0.6, signal
        return "data", 0.6, signal
    if app and app.layer and file.language in SOURCE_LANGUAGES - {"Shell"}:
        return app.layer, 0.5, Signal("application_uses", app.layer_package)
    return "other", 0.0, None
