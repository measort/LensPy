"""Measure a pinned real FastAPI route and its actual update block.

Run with the upstream project's locked Python environment; see README.md.
The upstream checkout is read-only. No network or existing database is used.
"""

from __future__ import annotations

import argparse
import asyncio
from contextlib import nullcontext
import difflib
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import time
import types
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

UPSTREAM_SHA = "f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd"
UPSTREAM_URL = "https://github.com/fastapi/full-stack-fastapi-template"
HERE = Path(__file__).resolve().parent
ROUTE = "backend/app/api/routes/items.py"
PYPROJECT = "backend/pyproject.toml"
ARMS = ("native", "handwritten", "lenspy")
OWNER_ID = uuid.UUID("00000000-0000-4000-8000-000000000001")
OTHER_ID = uuid.UUID("00000000-0000-4000-8000-000000000002")
ITEM_ID = uuid.UUID("00000000-0000-4000-8000-000000000003")
ABSENT_ID = uuid.UUID("00000000-0000-4000-8000-000000000004")
CREATED_AT = datetime(2026, 1, 1, tzinfo=UTC)


def git(upstream: Path, *args: str, input: str | None = None) -> str:
    return subprocess.check_output(
        ["git", "-C", str(upstream), *args], input=input, text=True
    ).strip()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def unified(path: str, original: str, updated: str) -> str:
    if original == updated:
        return ""
    header = f"diff --git a/{path} b/{path}\n"
    if not original:
        header += "new file mode 100644\n"
    return header + "".join(
        difflib.unified_diff(
            original.splitlines(keepends=True),
            updated.splitlines(keepends=True),
            fromfile=f"a/{path}" if original else "/dev/null",
            tofile=f"b/{path}",
        )
    )


def variants(upstream: Path, workspace: Path, *, verify_patches: bool = True) -> tuple[dict[str, Path], dict[str, Any]]:
    """Materialize actual route/helper patches and count the whole application diff."""
    original = (upstream / ROUTE).read_text()
    project = (upstream / PYPROJECT).read_text()
    assert original.count("    item.sqlmodel_update(update_dict)\n") == 1
    paths: dict[str, Path] = {}
    counts: dict[str, Any] = {}
    for arm in ARMS:
        root = workspace / arm
        (root / ROUTE).parent.mkdir(parents=True)
        (root / ROUTE).write_text(original)
        (root / PYPROJECT).write_text(project)
        patch_text = ""
        if arm != "native":
            module = f"benchmark_update_{arm}"
            modified = original.replace(
                "from app.api.deps import CurrentUser, SessionDep\n",
                f"from app.api.deps import CurrentUser, SessionDep\nfrom app.{module} import apply_candidate\n",
            ).replace("    item.sqlmodel_update(update_dict)\n", "    apply_candidate(item, update_dict)\n")
            helper = (HERE / "variants" / f"{arm}.py").read_text()
            patch_text += unified(ROUTE, original, modified)
            patch_text += unified(f"backend/app/{module}.py", "", helper)
            if arm == "lenspy":
                # Install this unreleased requirement from the LensPy checkout/wheel.
                # Keep the original upstream lock unchanged and record that fact.
                modified_project = project.replace("dependencies = [\n", 'dependencies = [\n    "lenspy==0.1.0a7",\n', 1)
                patch_text += unified(PYPROJECT, project, modified_project)
            git(root, "apply", "--check", "-", input=patch_text)
            stats = git(root, "apply", "--numstat", "-", input=patch_text)
            git(root, "apply", "-", input=patch_text)
            files = [
                {"path": path, "added": int(added), "removed": int(removed)}
                for added, removed, path in (line.split("\t") for line in stats.splitlines())
            ]
            # Committed copies are reviewable and executable with `git apply`.
            expected = HERE / "patches" / f"{arm}.patch"
            if verify_patches and expected.exists():
                if expected.read_text() != patch_text:
                    raise RuntimeError(f"stale patch: {expected}; regenerate with --write-patches")
        else:
            files = []
        (root / "application.patch").write_text(patch_text)
        paths[arm] = root
        counts[arm] = {
            "added": sum(f["added"] for f in files),
            "removed": sum(f["removed"] for f in files),
            "total_changed": sum(f["added"] + f["removed"] for f in files),
            "files": files,
            "patch_sha256": hashlib.sha256(patch_text.encode()).hexdigest(),
            "application_source_sha256": {
                str(path.relative_to(root)): digest(path)
                for path in sorted(root.rglob("*"))
                if path.is_file() and path.suffix in (".py", ".toml")
            },
        }
    return paths, counts


def load_file(name: str, path: Path) -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def metadata(upstream: Path) -> dict[str, Any]:
    import lenspy

    package = Path(lenspy.__file__).resolve().parent
    upstream_paths = (ROUTE, PYPROJECT, "backend/app/models.py", "backend/app/api/deps.py", "uv.lock")
    return {
        "python": sys.version,
        "platform": platform.platform(),
        "implementation": platform.python_implementation(),
        "clock": vars(time.get_clock_info("perf_counter")),
        "packages": {
            name: importlib.metadata.version(name)
            for name in ("lenspy", "fastapi", "sqlmodel", "pydantic", "pydantic-core", "starlette", "httpx", "sqlalchemy", "pyjwt")
        },
        "upstream": {"url": UPSTREAM_URL, "commit": UPSTREAM_SHA, "source_sha256": {name: digest(upstream / name) for name in upstream_paths}},
        "lenspy_source_sha256": {path.name: digest(path) for path in sorted(package.glob("*.py"))},
        "experiment_source_sha256": {
            str(path.relative_to(HERE)): digest(path)
            for path in sorted(HERE.rglob("*"))
            if path.is_file() and path.suffix in (".py", ".patch")
        },
    }


def stats(values: list[float]) -> dict[str, Any]:
    middle = statistics.median(values)
    return {
        "samples_us": values,
        "median_us": middle,
        "min_us": min(values),
        "max_us": max(values),
        "mad_us": statistics.median(abs(value - middle) for value in values),
    }


async def measure(
    upstream: Path, roots: dict[str, Path], args: argparse.Namespace, *,
    arms: tuple[str, ...] = ARMS, load_module=load_file, route_batch=None,
    completed_batch=None,
) -> dict[str, Any]:
    # Fixed, public fixture values: no production settings, credentials, or DB.
    os.environ.update({
        "PROJECT_NAME": "LensPy isolated route comparison",
        "SECRET_KEY": "lenspy-benchmark-public-fixture-secret-00000000",
        "DATABASE_URL": "postgresql://fixture:fixture@localhost:1/unused",
        "FIRST_SUPERUSER": "fixture@example.org",
        "FIRST_SUPERUSER_PASSWORD": "benchmark-public-fixture-password",
        "SENTRY_DSN": "",
    })
    sys.path.insert(0, str(upstream / "backend"))

    import httpx
    from fastapi import FastAPI, HTTPException
    from sqlalchemy import event
    from sqlalchemy.pool import StaticPool
    from sqlmodel import SQLModel, Session, create_engine, delete

    from app.api.deps import get_db
    from app.core.security import create_access_token
    from app.models import Item, ItemUpdate, User

    class SQLiteSession(Session):
        """Adapt the upstream PostgreSQL string UUID lookup to SQLite's binder."""

        def get(self, entity: Any, ident: Any, **options: Any) -> Any:
            if entity is User and isinstance(ident, str):
                ident = uuid.UUID(ident)
            return super().get(entity, ident, **options)

    engines: dict[str, Any] = {}
    clients: dict[str, httpx.AsyncClient] = {}
    transforms: dict[str, Any] = {}

    def row() -> Item:
        return Item(id=ITEM_ID, owner_id=OWNER_ID, title="Original title", description="Original description", created_at=CREATED_AT)

    def reset(arm: str) -> None:
        with Session(engines[arm]) as session:
            session.exec(delete(Item))
            session.exec(delete(User))
            session.add(User(id=OWNER_ID, email="owner@example.org", hashed_password="unused fixture", created_at=CREATED_AT))
            session.add(User(id=OTHER_ID, email="other@example.org", hashed_password="unused fixture", created_at=CREATED_AT))
            session.add(row())
            session.commit()

    def state(arm: str) -> dict[str, Any]:
        with Session(engines[arm]) as session:
            stored = session.get(Item, ITEM_ID)
            assert stored is not None
            return stored.model_dump(mode="json")

    tokens = {
        "owner": create_access_token(str(OWNER_ID), timedelta(days=1)),
        "other": create_access_token(str(OTHER_ID), timedelta(days=1)),
        "invalid": "invalid-fixture-token",
    }
    headers = {name: {"Authorization": f"Bearer {token}"} for name, token in tokens.items()}
    headers["absent"] = {}

    try:
        for arm in arms:
            root = roots[arm]
            if arm != "native":
                helper_name = f"app.benchmark_update_{arm}"
                helper = load_module(helper_name, root / f"backend/app/benchmark_update_{arm}.py")
                action = helper.apply_candidate

                def transform(item: Item, request: ItemUpdate, apply: Any = action) -> None:
                    update_dict = request.model_dump(exclude_unset=True)
                    apply(item, update_dict)
            else:
                def transform(item: Item, request: ItemUpdate) -> None:
                    # Keep the original direct call: no artificial native helper.
                    update_dict = request.model_dump(exclude_unset=True)
                    item.sqlmodel_update(update_dict)

            transforms[arm] = transform
            module = load_module(f"benchmark_items_{arm}", root / ROUTE)
            app = FastAPI()
            app.include_router(module.router, prefix="/api/v1")
            engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
            engines[arm] = engine
            SQLModel.metadata.create_all(engine)

            def dependency_for(selected_engine: Any):
                def session_dependency():
                    with SQLiteSession(selected_engine) as session:
                        yield session
                return session_dependency

            app.dependency_overrides[get_db] = dependency_for(engine)
            clients[arm] = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://fixture")
            reset(arm)

        cases = [
            ("both", {"title": "Updated title", "description": "Updated description"}, "owner", ITEM_ID, 200),
            ("title_only", {"title": "Updated title"}, "owner", ITEM_ID, 200),
            ("description_only", {"description": "Updated description"}, "owner", ITEM_ID, 200),
            ("description_null", {"description": None}, "owner", ITEM_ID, 200),
            ("empty_patch", {}, "owner", ITEM_ID, 200),
            ("extra_ignored", {"unrecognized": "ignored"}, "owner", ITEM_ID, 200),
            ("missing_item", {"title": "Updated"}, "owner", ABSENT_ID, 404),
            ("wrong_owner", {"title": "Updated"}, "other", ITEM_ID, 403),
            ("invalid_token", {"title": "Updated"}, "invalid", ITEM_ID, 403),
            ("missing_token", {"title": "Updated"}, "absent", ITEM_ID, 401),
            ("empty_title", {"title": ""}, "owner", ITEM_ID, 422),
            ("long_title", {"title": "x" * 256}, "owner", ITEM_ID, 422),
            ("wrong_title_type", {"title": 123}, "owner", ITEM_ID, 422),
            ("wrong_description_type", {"description": []}, "owner", ITEM_ID, 422),
            ("missing_body", None, "owner", ITEM_ID, 422),
            # A documented semantic delta: native fails at its SQL NOT NULL constraint.
            ("null_title", {"title": None}, "owner", ITEM_ID, None),
        ]
        checks: dict[str, Any] = {}
        for name, body, user, identity, expected in cases:
            results: dict[str, Any] = {}
            for arm in arms:
                reset(arm)
                before = state(arm)
                response = await clients[arm].put(f"/api/v1/items/{identity}", json=body, headers=headers[user])
                content = response.json() if response.headers.get("content-type", "").startswith("application/json") else response.text
                after = state(arm)
                status = expected if expected is not None else (500 if arm == "native" else 422)
                assert response.status_code == status, (name, arm, response.status_code, content)
                if status != 200:
                    assert after == before, (name, arm, "failed request changed database")
                else:
                    intended = {key: value for key, value in (body or {}).items() if key in ("title", "description")}
                    assert after == before | intended, (name, arm, "unexpected persistent update")
                    assert content == after, (name, arm, "response differs from persisted row")
                results[arm] = {"status": status, "body": content, "stored": after}
                if name == "null_title":
                    recovery = await clients[arm].put(f"/api/v1/items/{ITEM_ID}", json={"title": "Recovered title"}, headers=headers["owner"])
                    assert recovery.status_code == 200
                    assert state(arm) == before | {"title": "Recovered title"}
                    results[arm]["next_request_recovered"] = True
            if "handwritten" in results and "lenspy" in results:
                assert results["handwritten"] == results["lenspy"], (name, "candidate arms differ")
            if name != "null_title" and "native" in results and "handwritten" in results:
                assert results["native"] == results["handwritten"], (name, "native observable difference")
            checks[name] = results

        # Source snapshot and ORM identity contracts are checked outside timing.
        identity_checks: dict[str, Any] = {}
        for arm in arms:
            model = row()
            identity = id(model)
            request = ItemUpdate(title="Replacement", description=None)
            original_request = request.model_dump()
            transforms[arm](model, request)
            assert id(model) == identity
            assert request.model_dump() == original_request
            assert model.title == "Replacement" and model.description is None
            identity_checks[arm] = {"same_orm_identity": True, "request_unchanged": True}
            if arm != "native":
                before = model.model_dump()
                try:
                    transforms[arm](model, ItemUpdate(title=None))
                except HTTPException as error:
                    assert error.status_code == 422
                else:
                    raise AssertionError("candidate arm accepted null title")
                assert model.model_dump() == before
                identity_checks[arm]["rejection_before_orm_mutation"] = True

        # Independently prove that alternating payloads execute real UPDATEs.
        # Remove the SQL event hook before any measured batch.
        sql_probes: dict[str, Any] = {}
        for arm in arms:
            reset(arm)
            statements: list[str] = []

            def observe(connection: Any, cursor: Any, statement: str, parameters: Any, context: Any, many: bool) -> None:
                if statement.lstrip().upper().startswith("UPDATE "):
                    statements.append(statement)

            event.listen(engines[arm], "before_cursor_execute", observe)
            try:
                for title in ("Probe A", "Probe B", "Probe A"):
                    response = await clients[arm].put(f"/api/v1/items/{ITEM_ID}", json={"title": title}, headers=headers["owner"])
                    assert response.status_code == 200
                assert len(statements) == 3, (arm, "alternating writes not executed", statements)
                for _ in range(3):
                    response = await clients[arm].put(f"/api/v1/items/{ITEM_ID}", json={}, headers=headers["owner"])
                    assert response.status_code == 200
                assert len(statements) == 3, (arm, "empty patch unexpectedly wrote")
                sql_probes[arm] = {"alternating_requests": 3, "sql_updates": 3, "empty_requests": 3, "empty_sql_updates": 0}
            finally:
                event.remove(engines[arm], "before_cursor_execute", observe)

        scenarios = {
            "title_only": [{"title": "Updated A"}, {"title": "Updated B"}],
            "description_only": [{"description": "Updated A"}, {"description": "Updated B"}],
            "both": [{"title": "Updated A", "description": "Updated A"}, {"title": "Updated B", "description": "Updated B"}],
            "empty_patch": [{}, {}],
        }
        rng = random.Random(args.seed)
        results: dict[str, Any] = {}
        orders: list[dict[str, Any]] = []
        for scenario, bodies in scenarios.items():
            request_models = [ItemUpdate.model_validate(body) for body in bodies]
            encoded = [json.dumps(body).encode() for body in bodies]
            samples = {kind: {arm: [] for arm in arms} for kind in ("hotpath", "asgi")}
            for round_index in range(args.samples):
                # A randomized starting permutation, then balanced rotations, avoids
                # always measuring the same arm after warmup or at a cooler CPU state.
                if round_index % len(arms) == 0:
                    base = list(arms)
                    rng.shuffle(base)
                offset = round_index % len(arms)
                order = base[offset:] + base[:offset]
                orders.append({"scenario": scenario, "round": round_index, "arms": order})
                for arm in order:
                    transform = transforms[arm]
                    model = row()
                    for index in range(args.warmup_hotpath):
                        transform(model, request_models[index % 2])
                    model = row()
                    start = time.perf_counter_ns()
                    for index in range(args.hotpath_iterations):
                        transform(model, request_models[index % 2])
                    elapsed = time.perf_counter_ns() - start
                    samples["hotpath"][arm].append(elapsed / args.hotpath_iterations / 1000)

                    reset(arm)
                    client = clients[arm]
                    request_headers = headers["owner"] | {"Content-Type": "application/json"}
                    url = f"/api/v1/items/{ITEM_ID}"
                    for index in range(args.warmup_requests):
                        response = await client.put(url, content=encoded[index % 2], headers=request_headers)
                        assert response.status_code == 200
                    reset(arm)
                    context = nullcontext() if route_batch is None else route_batch(arm, scenario)
                    with context:
                        start = time.perf_counter_ns()
                        for index in range(args.requests):
                            response = await client.put(url, content=encoded[index % 2], headers=request_headers)
                            assert response.status_code == 200
                        elapsed = time.perf_counter_ns() - start
                    samples["asgi"][arm].append(elapsed / args.requests / 1000)
                    expected_body = bodies[(args.requests - 1) % 2]
                    persisted = state(arm)
                    for key, value in expected_body.items():
                        assert persisted[key] == value
                    if completed_batch is not None:
                        completed_batch(arm, scenario, elapsed, persisted)
            results[scenario] = {kind: {arm: stats(values) for arm, values in entries.items()} for kind, entries in samples.items()}
        return {"correctness": checks, "identity": identity_checks, "sql_probes": sql_probes, "measurements": results, "orders": orders}
    finally:
        for client in clients.values():
            await client.aclose()
        for engine in engines.values():
            engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--samples", type=int, default=9)
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--hotpath-iterations", "--hot-iterations", type=int, default=4000)
    parser.add_argument("--warmup-requests", type=int, default=20)
    parser.add_argument("--warmup-hotpath", type=int, default=400)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--write-patches", action="store_true")
    args = parser.parse_args()
    upstream = args.upstream.resolve()
    if git(upstream, "rev-parse", "HEAD") != UPSTREAM_SHA:
        parser.error(f"upstream must be checked out at {UPSTREAM_SHA}")
    if git(upstream, "status", "--porcelain", "--untracked-files=no"):
        parser.error("upstream has tracked changes; use a pristine checkout")
    for key in ("samples", "requests", "hotpath_iterations", "warmup_requests", "warmup_hotpath"):
        if getattr(args, key) <= 0:
            parser.error(f"{key} must be positive")
    if not args.write_patches and args.output is None:
        parser.error("provide --output or --write-patches")
    with tempfile.TemporaryDirectory(prefix="lenspy-realworld-") as temporary:
        roots, counts = variants(upstream, Path(temporary), verify_patches=not args.write_patches)
        if args.write_patches:
            (HERE / "patches").mkdir(exist_ok=True)
            for arm in ("handwritten", "lenspy"):
                (HERE / "patches" / f"{arm}.patch").write_text((roots[arm] / "application.patch").read_text())
        if args.output is not None:
            started = datetime.now(UTC)
            result = asyncio.run(measure(upstream, roots, args))
            result = {
                "schema": 1,
                "started_at": started.isoformat(),
                "completed_at": datetime.now(UTC).isoformat(),
                "metadata": metadata(upstream),
                "settings": {key: value for key, value in vars(args).items() if key not in ("upstream", "output", "write_patches")},
                "diff_numstat": counts,
                "limits": [
                    "Route-level ASGI roundtrip; no TCP, reverse proxy, frontend, password login, or deployment load.",
                    "SQLite in-memory real transactions replace upstream PostgreSQL; not a PostgreSQL performance prediction.",
                    "The common SQLite Session fixture converts User string UUID lookups to UUID objects; original JWT auth and DB lookups remain active.",
                    "Native SQLModel mutation is a separate semantic reference; checked arms validate before any ORM field mutation.",
                    "No nested artificial payload. Exact upstream scalar Item/ItemUpdate/ItemPublic models and authentication dependencies.",
                    "Two LensPy optic tokens are prepared at module load; per-request edits, patch planning, copying, validation, and ORM mutation are timed.",
                    "Original upstream dependency lock is retained. LensPy is installed locally without deps, not resolved from PyPI.",
                    "Timers cover batches; samples are batch-mean service times, not individual request percentiles.",
                ],
                **result,
            }
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
            print(json.dumps({"output": str(args.output), "diff_numstat": counts, "correctness_cases": len(result["correctness"])}))


if __name__ == "__main__":
    main()
