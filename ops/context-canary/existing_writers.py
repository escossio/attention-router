"""Build maintenance-only overlays from pinned existing writer source files.

No Docker command, database connection or process restart is performed here.
The release executor supplies read-only extracts from the exact existing images,
checks their hashes, and mounts the resulting files on those same services.
Unknown source layouts fail before an overlay can be completed.
"""

from __future__ import annotations

import argparse
import ast
from hashlib import sha256
import json
import os
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]
INFRA = "attention_router/infrastructure/"
WEB = "attention_router/web/"
COMMON = (INFRA + "maintenance_gate.py", WEB + "maintenance_gate.py")
VECTOR_MODULE = "attention_router/application/conversation_vectors.py"
SUPPLEMENTS = {"vector": ("attention_router/application/context_index_fence.py",),
               "worker": (INFRA + "worker_shutdown.py",)}
COMPONENTS = {
    "worker": (INFRA + "worker.py", "attention_router/application/voice_backfill.py"),
    "api": (WEB + "app.py", INFRA + "google_contacts_runtime.py"),
    "vector": (WEB + "passive_vector_app.py", INFRA + "conversation_vector_runtime.py", VECTOR_MODULE),
    "internal-ingress": (WEB + "internal_ingress_app.py",),
    "neutral-ingress": (WEB + "ingress_app.py", WEB + "integration_ingress.py",
                        WEB + "dual_ingress_server.py", WEB + "maestro_relay_ingress.py"),
    "maestro": (WEB + "maestro_standalone_server.py", WEB + "maestro_relay_ingress.py"),
    "artifact-worker": ("runner.py",),
}
PARTICIPANTS = {
    "worker": ("worker",), "api": ("api-http",),
    "vector": ("vector-http", "vector-cycle"),
    "internal-ingress": ("internal-ingress-http", "internal-ingress-executor"),
    # Both listeners and the standalone instance join the SAME existing
    # participant. The executor must attest every instance, not just this name.
    "neutral-ingress": ("neutral-ingress-http",), "maestro": ("neutral-ingress-http",),
    "artifact-worker": ("artifact-worker",),
}


def require(value, reason="WRITER_SOURCE_LAYOUT_CHANGED"):
    if not value:
        raise ValueError(reason)


def once(source, before, after):
    require(source.count(before) == 1)
    return source.replace(before, after)


def indent(source, spaces):
    return "".join(" " * spaces + line if line.strip() else line
                   for line in source.splitlines(keepends=True))


def imports(source, web=False):
    anchor = "from attention_router.infrastructure.db import SessionLocal\n"
    extra = ("from attention_router.infrastructure.maintenance_gate import runtime_admission"
             + ("\n" if web else ", observe_runtime\n"))
    if web:
        extra += "from attention_router.web.maintenance_gate import install_maintenance_middleware\n"
    return once(source, anchor, anchor + extra)


def vector_compatibility(source, root):
    """Keep legacy retrieval intact; carry only current fenced job execution."""
    require("fence_index_writer_if_installed" not in source,
            "WRITER_VECTOR_ALREADY_COMPATIBLE")
    legacy = ast.parse(source)
    cycles = [node for node in legacy.body if isinstance(node, ast.FunctionDef) and node.name == "cycle"]
    require(len(cycles) == 1)
    cycle = cycles[0]
    require([arg.arg for arg in cycle.args.args] == ["session_factory", "provider", "batch_size"])
    current = (Path(root) / VECTOR_MODULE).read_text()
    names = ("_owns_vector_claim", "_retry_fence_contended_job", "cycle")
    functions = {node.name: ast.get_source_segment(current, node)
                 for node in ast.parse(current).body
                 if isinstance(node, ast.FunctionDef) and node.name in names}
    require(set(functions) == set(names))
    lines = source.splitlines(keepends=True)
    source = ("".join(lines[:cycle.lineno - 1])
              + "\n\n".join(functions[name] for name in names) + "\n"
              + "".join(lines[cycle.end_lineno:]))
    source = once(source, "from sqlalchemy import text\n",
                  "from sqlalchemy import text\nfrom sqlalchemy.exc import DBAPIError\n"
                  "from attention_router.application.context_index_fence import fence_index_writer_if_installed\n")
    return source


def transform(path, source, root=ROOT):
    require("attention_router.infrastructure.maintenance_gate" not in source
            and "attention_router.web.maintenance_gate" not in source,
            "WRITER_ALREADY_INSTRUMENTED")
    if path == VECTOR_MODULE:
        source = vector_compatibility(source, root)
    elif path == INFRA + "worker.py":
        source = imports(source)
        source = once(source, "    start_voice_backfill()\n    logger.info",
                      '    observe_runtime("worker")\n    start_voice_backfill()\n    logger.info')
        start = source.index("    while True:\n        transport_ready = probe_transport_ready()",
                             source.index("def run_forever()"))
        end = source.index("        time.sleep(settings.worker_poll_interval_seconds)", start)
        body = source[start + len("    while True:\n"):end]
        source = (source[:start] + '    while True:\n        with runtime_admission("worker") as admitted:\n'
                  + "            if admitted:\n" + indent(body, 8) + source[end:])
        source = once(source, "    start_voice_backfill()", "    start_voice_backfill(shutdown)")
        source = once(source, '    while True:\n        with runtime_admission("worker") as admitted:',
                      '    while not shutdown.stopping:\n        with shutdown.admission("worker") as admitted:')
        source = once(source, "        time.sleep(settings.worker_poll_interval_seconds)",
                      "        shutdown.wait(settings.worker_poll_interval_seconds)")
        node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "run_forever")
        lines = source.splitlines(keepends=True)
        lines[node.lineno - 1] = 'def _run_forever(shutdown):\n'
        lines[node.lineno - 1:node.lineno - 1] = [
            'def run_forever():\n',
            '    from attention_router.infrastructure.worker_shutdown import WorkerShutdown\n',
            '    with WorkerShutdown() as shutdown:\n',
            '        _run_forever(shutdown)\n\n\n']
        source = ''.join(lines)
    elif path == "attention_router/application/voice_backfill.py":
        source = once(source, "    from attention_router.infrastructure.db import SessionLocal\n",
                      '    from attention_router.infrastructure.db import SessionLocal\n'
                      '    from attention_router.infrastructure.maintenance_gate import runtime_admission, observe_runtime\n'
                      '\n    observe_runtime("voice-backfill")\n')
        source = once(source, "                with SessionLocal() as session:\n                    cycle(session)",
                      '                with runtime_admission("voice-backfill") as admitted:\n'
                      '                    if admitted:\n                        with SessionLocal() as session:\n'
                      '                            cycle(session)')
        source = once(source, "def start_voice_backfill():", "def start_voice_backfill(shutdown):")
        source = once(source, "        while True:", "        while not shutdown.stopping:")
        source = once(source, 'with runtime_admission("voice-backfill") as admitted:',
                      'with shutdown.admission("voice-backfill") as admitted:')
        source = once(source, "            time.sleep(history_interval_seconds())",
                      "            shutdown.wait(history_interval_seconds())")
        source = once(source, '    threading.Thread(target=run, name="voice-history", daemon=True).start()',
                      '    return shutdown.start_thread(run, "voice-history")')
    elif path == WEB + "app.py":
        source = imports(source, web=True)
        source = once(source, 'app = FastAPI(title="Attention Router", version="0.1.0")\n',
                      'app = FastAPI(title="Attention Router", version="0.1.0")\n'
                      'install_maintenance_middleware(app, "api-http")\n')
        source = once(source, "def startup() -> None:\n    with SessionLocal() as session:\n"
                      "        seed_policies(session)\n        session.commit()",
                      'def startup() -> None:\n    with runtime_admission("api-http") as admitted:\n'
                      '        if admitted:\n            with SessionLocal() as session:\n'
                      '                seed_policies(session)\n                session.commit()')
    elif path == INFRA + "google_contacts_runtime.py":
        source = imports(source)
        source = once(source, "                with SessionLocal() as session:\n                    service.sync_one(session)",
                      '                with runtime_admission("contacts-cycle") as admitted:\n'
                      '                    if admitted:\n                        with SessionLocal() as session:\n'
                      '                            service.sync_one(session)')
        source = once(source, '        threading.Thread(target=run, name="google-contacts-sync", daemon=True).start()',
                      '        observe_runtime("contacts-cycle")\n'
                      '        threading.Thread(target=run, name="google-contacts-sync", daemon=True).start()')
        start = source.index("            try:\n                with SessionLocal() as session:\n                    reconcile(session)")
        end = source.index("            stop.wait(30)", start)
        # Include the original exception handler and its failure-counter write
        # inside the SAME reservation. Never move it after admission release.
        body = source[start:end]
        source = (source[:start] + '            try:\n                with runtime_admission("conversation-context-cycle") as admitted:\n'
                  + '                    if admitted:\n' + indent(body, 12)
                  + '            except Exception:\n                logging.getLogger(__name__).warning("conversation_context_gate_failed")\n'
                  + source[end:])
        source = once(source, '        threading.Thread(target=run, name="conversation-context", daemon=True).start()',
                      '        observe_runtime("conversation-context-cycle")\n'
                      '        threading.Thread(target=run, name="conversation-context", daemon=True).start()')
    elif path == WEB + "passive_vector_app.py":
        source = once(source, "from attention_router.infrastructure.conversation_vector_runtime import install\n",
                      "from attention_router.infrastructure.conversation_vector_runtime import install\n"
                      "from attention_router.web.maintenance_gate import install_maintenance_middleware\n")
        source = once(source, "\n\n\ndef get_session():",
                      '\ninstall_maintenance_middleware(app, "vector-http")\n\n\ndef get_session():')
    elif path == INFRA + "conversation_vector_runtime.py":
        source = once(source, "from attention_router.application.conversation_hybrid import search\n",
                      "from attention_router.application.conversation_hybrid import search\n"
                      "from attention_router.infrastructure.maintenance_gate import runtime_admission, observe_runtime\n")
        source = once(source, "        from attention_router.infrastructure.db import SessionLocal\n\n        def run():",
                      '        from attention_router.infrastructure.db import SessionLocal\n\n'
                      '        observe_runtime("vector-cycle")\n\n        def run():')
        source = once(source, "                    cycle(SessionLocal, batch_size=4)",
                      '                    with runtime_admission("vector-cycle") as admitted:\n'
                      '                        if admitted:\n                            cycle(SessionLocal, batch_size=4)')
    elif path == WEB + "internal_ingress_app.py":
        source = once(source, "from attention_router.web.internal_security import verify_internal_signature\n",
                      "from attention_router.web.internal_security import verify_internal_signature\n"
                      "from attention_router.web.maintenance_gate import install_maintenance_middleware, guarded_ingress_call\n")
        source = once(source, '    @app.get("/health/live", tags=["health"])',
                      '    install_maintenance_middleware(app, "internal-ingress-http", '
                      'extra_participants=("internal-ingress-executor",))\n\n'
                      '    @app.get("/health/live", tags=["health"])')
        for name in ("process_internal_event", "process_media_notification"):
            source = once(source, "            internal_ingress_executor,\n            " + name + ",",
                          "            internal_ingress_executor,\n            guarded_ingress_call,\n            " + name + ",")
    elif path == WEB + "ingress_app.py":
        source = once(source, "    app.include_router(build_integration_ingress_router())",
                      '    from attention_router.web.maintenance_gate import install_maintenance_middleware\n'
                      '    from attention_router.web.integration_ingress import maintenance_unavailable_response\n'
                      '    install_maintenance_middleware(app, "neutral-ingress-http", '
                      'unavailable_response=maintenance_unavailable_response)\n'
                      '    app.include_router(build_integration_ingress_router())')
    elif path == WEB + "integration_ingress.py":
        source = once(source, "def _success(result: AdmissionResult) -> JSONResponse:",
                      'def maintenance_unavailable_response(scope):\n'
                      '    if scope.get("path") != INTEGRATION_INGRESS_PATH:\n        return None\n'
                      '    return _error(request_id=new_id(), error_code="INGRESS_UNAVAILABLE",\n'
                      '                  status_code=503, headers={"Retry-After": "2"})\n\n\n'
                      'def _success(result: AdmissionResult) -> JSONResponse:')
    elif path == WEB + "maestro_relay_ingress.py":
        source = once(source, "    app.include_router(build_maestro_relay_router())",
                      '    from attention_router.web.maintenance_gate import install_maintenance_middleware\n'
                      '    install_maintenance_middleware(app, "neutral-ingress-http",\n'
                      '        unavailable_response=lambda scope: _response("UNAVAILABLE", 503))\n'
                      '    app.include_router(build_maestro_relay_router())')
    elif path in (WEB + "dual_ingress_server.py", WEB + "maestro_standalone_server.py"):
        expected = 2 if path.endswith("dual_ingress_server.py") else 1
        require(source.count('lifespan="off"') == expected)
        source = source.replace('lifespan="off"', 'lifespan="on"')
    elif path == "runner.py":
        source = imports(source)
        source = once(source, 'print("ARTIFACT_UNDERSTANDING_WORKER=STARTED", flush=True)',
                      'observe_runtime("artifact-worker")\n'
                      'print("ARTIFACT_UNDERSTANDING_WORKER=STARTED", flush=True)')
        start = source.index("    with SessionLocal() as session:\n", source.index("while RUNNING:"))
        end = source.index("    if processed:", start)
        body = source[start:end]
        # Legacy catches exceptions after rollback. Make uncertainty durable
        # inside admission and preserve its existing log outside admission.
        body = once(body, '        except Exception as exc:\n            session.rollback()\n'
                    '            print("ARTIFACT_UNDERSTANDING_CYCLE=FAILED TYPE=" + type(exc).__name__, flush=True)\n',
                    '        except Exception:\n            session.rollback()\n            raise\n')
        source = (source[:start] + '    try:\n        with runtime_admission("artifact-worker") as admitted:\n'
                  + '            if admitted:\n' + indent(body, 12)
                  + '    except Exception as exc:\n'
                  + '        print("ARTIFACT_UNDERSTANDING_CYCLE=FAILED TYPE=" + type(exc).__name__, flush=True)\n'
                  + source[end:])
    else:
        raise ValueError("WRITER_FILE_NOT_SUPPORTED")
    compile(source, path, "exec")
    return source


def build_overlay(*, component, sources, expected_hashes, output, root=ROOT, runtime_uid=None):
    """Prepare a new private directory; never overwrite a prior package."""
    require(component in COMPONENTS, "WRITER_COMPONENT_INVALID")
    paths = COMPONENTS[component]
    runtime_uid = os.geteuid() if runtime_uid is None else runtime_uid
    require(type(runtime_uid) is int and 0 <= runtime_uid <= 2 ** 31 - 1,
            "WRITER_RUNTIME_UID_INVALID")
    require(os.geteuid() in (0, runtime_uid), "WRITER_RUNTIME_UID_UNAVAILABLE")
    require(set(expected_hashes) == set(paths), "WRITER_MANIFEST_INCOMPLETE")
    sources, output, root = Path(sources), Path(output), Path(root)
    require(not output.exists(), "WRITER_OUTPUT_ALREADY_EXISTS")
    files = {}
    hashes = {}
    for name in paths:
        path = sources / name
        require(path.is_file() and not path.is_symlink(), "WRITER_SOURCE_INVALID")
        original = path.read_bytes()
        digest = sha256(original).hexdigest()
        require(isinstance(expected_hashes[name], str)
                and re.fullmatch(r"[0-9a-f]{64}", expected_hashes[name])
                and digest == expected_hashes[name], "WRITER_SOURCE_HASH_MISMATCH")
        files[name] = transform(name, original.decode(), root).encode()
        hashes[name] = {"before": digest, "after": sha256(files[name]).hexdigest()}
    for name in (*COMMON, *SUPPLEMENTS.get(component, ())):
        files[name] = (root / name).read_bytes()
        compile(files[name], name, "exec")
        hashes[name] = {"before": None, "after": sha256(files[name]).hexdigest()}
    output.mkdir(mode=0o700)
    for name, data in files.items():
        target = output / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o600)
        if runtime_uid != os.geteuid():
            os.chown(target, runtime_uid, -1)
    manifest = {"version": 1, "component": component,
                "participants": PARTICIPANTS[component], "files": hashes,
                "authority": "PREPARATION_ONLY_REQUIRES_OPERATIONAL_AUTHORIZATION"}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (output / "manifest.json").chmod(0o600)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", choices=COMPONENTS)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runtime-uid", type=int)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        build_overlay(component=args.component, sources=args.sources,
                      expected_hashes=json.loads(args.manifest.read_text()), output=args.output,
                      runtime_uid=args.runtime_uid)
    except (ValueError, OSError, SyntaxError, UnicodeError, TypeError):
        raise SystemExit("EXISTING_WRITER_PREPARATION_REFUSED") from None
    print("EXISTING_WRITER_OVERLAY_PREPARED")


if __name__ == "__main__":
    main()
