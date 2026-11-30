"""Private, create-once maintenance refusal evidence. Never serialize exceptions.

The parent gives each invocation an exact context and verifies the same binding
on return. This evidence reports refusal; it cannot authorize or resume work.
"""
from datetime import UTC, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import stat

PERSISTENCE_EXIT = 73
CONTEXT_NAME = "failure-context.json"
RECEIPT_NAME = "failure-receipt.json"
REFERENCE_NAME = "failure-reference.json"
ENVIRONMENT = "ANDY_OPERATION_FAILURE_CONTEXT"
PHASES = {"maintenance_apply", "maintenance_rollback"}
SUBSTEPS = {"preflight", "freeze", "initial_custody", "legacy_stop", "intermediate_custody",
            "peer_stop", "final_custody", "overlay_install", "gate_initialize", "gate_drain",
            "gate_hold", "journal"}
COMPONENTS = {"worker", "api", "vector", "internal-ingress", "neutral-ingress", "maestro", "artifact-worker"}
COUNTERS = {"clients", "unknown_clients", "busy_clients", "background_writers", "active_claims",
            "active", "uncertain", "missing"}
STATES = {"RUNNING", "FROZEN", "STOPPED", "DRAINING", "HELD", "UNKNOWN"}
EXCEPTION_TYPES = {"ValueError", "RuntimeError", "TimeoutError", "PermissionError", "OSError",
                   "FileNotFoundError", "JSONDecodeError", "GateError", "KeyboardInterrupt",
                   "SystemExit", "TimeoutExpired", "CalledProcessError", "CommandRefused", "OTHER_EXCEPTION"}
# Literal reviewed guard codes; no prefixes, free-form messages or dynamic registry.
GUARD_CODES = {
    'GATE_ABSOLUTE_PATH_REQUIRED',
    'GATE_ALLOWED_UIDS_INVALID',
    'GATE_BINDING_INVALID',
    'GATE_BINDING_MISMATCH',
    'GATE_CALLER_GROUP_REQUIRED',
    'GATE_CALLER_UID_INVALID',
    'GATE_DIRECTORY_INVALID',
    'GATE_DRAIN_TIMEOUT',
    'GATE_DUPLICATE_FIELD',
    'GATE_EXECUTION_ALREADY_ATTEMPTED',
    'GATE_EXECUTION_CHANGED',
    'GATE_EXECUTION_INVALID',
    'GATE_EXECUTION_LOCK_INVALID',
    'GATE_EXECUTION_LOCK_REPLACED',
    'GATE_GROUP_CONFIGURATION_INVALID',
    'GATE_GROUP_INVALID',
    'GATE_GROUP_OWNER_REQUIRED',
    'GATE_HOLD_INVALID',
    'GATE_HOLD_MISMATCH',
    'GATE_LEDGER_INVALID',
    'GATE_LEDGER_LIMIT',
    'GATE_LOCK_INVALID',
    'GATE_LOCK_REPLACED',
    'GATE_LOCK_TIMEOUT',
    'GATE_MAINTENANCE_ALREADY_HELD',
    'GATE_NOT_DRAINED',
    'GATE_OTHER_WINDOW_ACTIVE',
    'GATE_OWNER_INVALID',
    'GATE_OWNER_MISMATCH',
    'GATE_PARTICIPANTS_INVALID',
    'GATE_PARTICIPANT_NOT_ENROLLED',
    'GATE_RECONCILIATION_REQUIRED',
    'GATE_RESERVATION_INVALID',
    'GATE_RESERVATION_MISMATCH',
    'GATE_RESUME_BLOCKED',
    'GATE_ROSTER_INVALID',
    'GATE_SEEN_INVALID',
    'GATE_STATE_FILE_INVALID',
    'GATE_STATE_INVALID',
    'GATE_TIMEOUT_INVALID',
    'GATE_WINDOW_INVALID',
    'GATE_WINDOW_MISMATCH',

    'EXISTING_GATE_CONTAINER_INVENTORY_CHANGED',
    'EXISTING_GATE_CONTAINER_INVENTORY_INVALID',
    'EXISTING_GATE_DIRECTORY_INVALID',
    'EXISTING_GATE_DIRECTORY_POLICY_CHANGED',
    'EXISTING_GATE_GID_CONTAINER_IN_USE',
    'EXISTING_GATE_GID_CONTAINER_PRIMARY',
    'EXISTING_GATE_GID_PRIMARY_USER',
    'EXISTING_GATE_GID_PROCESS_IN_USE',
    'EXISTING_GATE_GID_REGISTERED',
    'EXISTING_GATE_GROUPS_INVALID',
    'EXISTING_GATE_GROUP_POLICY_INVALID',
    'EXISTING_GATE_INCOMPLETE_GROUP_POLICY',
    'EXISTING_GATE_NUMERIC_GROUPS_REQUIRED',
    'EXISTING_GATE_NUMERIC_ID_REQUIRED',
    'EXISTING_GATE_OPERATOR_MEMBERSHIP_FAILED',
    'EXISTING_GATE_OWNER_INVALID',
    'EXISTING_GATE_ROOT_OPERATOR_REQUIRED',
    'EXISTING_GATE_UID_ROSTER_INVALID',
    'EXISTING_RUNTIME_ACTIVE_CONFIGURATION_REQUIRED',
    'EXISTING_RUNTIME_API_COMMAND_INVALID',
    'EXISTING_RUNTIME_APPROVAL_ALREADY_USED',
    'EXISTING_RUNTIME_APPROVAL_REQUIRED',
    'EXISTING_RUNTIME_ARCHIVE_CHANGED',
    'EXISTING_RUNTIME_ARCHIVE_MISMATCH',
    'EXISTING_RUNTIME_AUTHORITY_REQUIRED',
    'EXISTING_RUNTIME_BASELINE_ALREADY_ENROLLED',
    'EXISTING_RUNTIME_BASELINE_ALREADY_PAUSED',
    'EXISTING_RUNTIME_BASELINE_CHANGED',
    'EXISTING_RUNTIME_BUSY',
    'EXISTING_RUNTIME_CLOSE_GATEWAY_FIRST',
    'EXISTING_RUNTIME_COMMAND_REFUSED',
    'EXISTING_RUNTIME_COMPOSE_FILES_INVALID',
    'EXISTING_RUNTIME_COMPOSE_IDENTITY_REQUIRED',
    'EXISTING_RUNTIME_COMPOSE_SOURCE_MISSING',
    'EXISTING_RUNTIME_CONTAINER_INVALID',
    'EXISTING_RUNTIME_CUSTODY_IMPLEMENTATION_REQUIRED',
    'EXISTING_RUNTIME_CUSTODY_PROOF_REFUSED',
    'EXISTING_RUNTIME_DATABASE_IDENTITY_CHANGED',
    'EXISTING_RUNTIME_DISABLE_AUTHORITY_FIRST',
    'EXISTING_RUNTIME_DISABLE_CANARY_FIRST',
    'EXISTING_RUNTIME_DUPLICATE_FIELD',
    'EXISTING_RUNTIME_ENVIRONMENT_DENIED',
    'EXISTING_RUNTIME_ENVIRONMENT_VALUE',
    'EXISTING_RUNTIME_EXISTING_CONTAINER_REQUIRED',
    'EXISTING_RUNTIME_FILE_CHANGED',
    'EXISTING_RUNTIME_FILE_TOO_LARGE',
    'EXISTING_RUNTIME_GATEWAY_CHANGED',
    'EXISTING_RUNTIME_GATEWAY_FIELDS',
    'EXISTING_RUNTIME_GATEWAY_SOURCE_INVALID',
    'EXISTING_RUNTIME_GATE_GROUP_ALREADY_ASSIGNED',
    'EXISTING_RUNTIME_GATE_GROUP_COLLISION',
    'EXISTING_RUNTIME_GATE_GROUP_NOT_INSTALLED',
    'EXISTING_RUNTIME_GATE_MOUNT_REQUIRED',
    'EXISTING_RUNTIME_GATE_PATH_INVALID',
    'EXISTING_RUNTIME_GATE_POLICY_CHANGED',
    'EXISTING_RUNTIME_IDENTITY_NOT_ACTIVE',
    'EXISTING_RUNTIME_IMAGE_IMMUTABLE_REQUIRED',
    'EXISTING_RUNTIME_INPUT_CHANGED',
    'EXISTING_RUNTIME_INSTALLED_INSTANCE_CHANGED',
    'EXISTING_RUNTIME_INSTALL_RECEIPT_ALREADY_EXISTS',
    'EXISTING_RUNTIME_INSTALL_RECEIPT_CHANGED',
    'EXISTING_RUNTIME_INSTALL_RECEIPT_MISMATCH',
    'EXISTING_RUNTIME_LIVE_CAPABILITIES_CHANGED',
    'EXISTING_RUNTIME_LIVE_COMMAND_CHANGED',
    'EXISTING_RUNTIME_LIVE_ENVIRONMENT_CHANGED',
    'EXISTING_RUNTIME_LIVE_IDENTITY_CHANGED',
    'EXISTING_RUNTIME_LIVE_IMAGE_CHANGED',
    'EXISTING_RUNTIME_LIVE_MOUNTS_CHANGED',
    'EXISTING_RUNTIME_LIVE_MOUNT_MODE_CHANGED',
    'EXISTING_RUNTIME_LIVE_MOUNT_SOURCE_CHANGED',
    'EXISTING_RUNTIME_LIVE_SUPPLEMENTAL_GROUPS_CHANGED',
    'EXISTING_RUNTIME_LIVE_USER_CHANGED',
    'EXISTING_RUNTIME_LOCK_MODE',
    'EXISTING_RUNTIME_MAESTRO_COMPOSE_LAYOUT_CHANGED',
    'EXISTING_RUNTIME_MAESTRO_NETWORK_LAYOUT_CHANGED',
    'EXISTING_RUNTIME_MAESTRO_SERVICE_LAYOUT_CHANGED',
    'EXISTING_RUNTIME_MAESTRO_TEMPLATE_UNKNOWN_INPUT',
    'EXISTING_RUNTIME_MAINTENANCE_BASELINE_MISMATCH',
    'EXISTING_RUNTIME_MAINTENANCE_CONFIG_CHANGED',
    'EXISTING_RUNTIME_MAINTENANCE_INPUT_CHANGED',
    'EXISTING_RUNTIME_MAINTENANCE_MOUNT_COLLISION',
    'EXISTING_RUNTIME_MAINTENANCE_NOT_DRAINED',
    'EXISTING_RUNTIME_MAINTENANCE_NOT_INSTALLED',
    'EXISTING_RUNTIME_MAINTENANCE_PACKAGE_CHANGED',
    'EXISTING_RUNTIME_MAINTENANCE_PACKAGE_NOT_PREPARED',
    'EXISTING_RUNTIME_MAINTENANCE_RECEIPT_INVALID',
    'EXISTING_RUNTIME_MAINTENANCE_RECEIPT_MISMATCH',
    'EXISTING_RUNTIME_MAINTENANCE_REQUIRED',
    'EXISTING_RUNTIME_MAINTENANCE_REQUIRES_BASELINE_SCHEMA',
    'EXISTING_RUNTIME_MOUNT_DESTINATION',
    'EXISTING_RUNTIME_MOUNT_INVALID',
    'EXISTING_RUNTIME_NETWORK_MISMATCH',
    'EXISTING_RUNTIME_NEW_GATE_REQUIRED',
    'EXISTING_RUNTIME_NEW_PACKAGE_REQUIRED',
    'EXISTING_RUNTIME_NUMERIC_RUNTIME_UID_REQUIRED',
    'EXISTING_RUNTIME_OPERATION_INVALID',
    'EXISTING_RUNTIME_OPERATOR_GATE_CONFIGURATION_CHANGED',
    'EXISTING_RUNTIME_OVERLAY_FIELDS',
    'EXISTING_RUNTIME_PACKAGE_CHANGED',
    'EXISTING_RUNTIME_PACKAGE_INVALID',
    'EXISTING_RUNTIME_PATH_INVALID',
    'EXISTING_RUNTIME_POSTCONDITION_FAILED',
    'EXISTING_RUNTIME_POST_STOP_CUSTODY_REFUSED',
    'EXISTING_RUNTIME_PREPARE_INPUTS_REQUIRED',
    'EXISTING_RUNTIME_PRIVATE_MODE',
    'EXISTING_RUNTIME_PROMOTION_MISMATCH',
    'EXISTING_RUNTIME_ROLLBACK_PROOF_CHANGED',
    'EXISTING_RUNTIME_ROLLBACK_PROOF_REQUIRED',
    'EXISTING_RUNTIME_SECRET_MUST_BE_READ_ONLY',
    'EXISTING_RUNTIME_SHARED_GATE_UID_UNSUPPORTED',
    'EXISTING_RUNTIME_SOURCE_SHA_INVALID',
    'EXISTING_RUNTIME_STATE_REFUSED',
    'EXISTING_RUNTIME_STOP_ATTEMPT_ALREADY_EXISTS',
    'EXISTING_RUNTIME_USE_EXPLICIT_BINDS',
    'EXISTING_RUNTIME_VOLUME_MISMATCH',
    'EXISTING_RUNTIME_VOLUME_TYPE',
    'EXISTING_RUNTIME_WRITER_ALREADY_PAUSED',
    'EXISTING_RUNTIME_WRITER_BASELINE_CHANGED',
    'EXISTING_RUNTIME_WRITER_CHANGED_BEFORE_FREEZE',
    'EXISTING_RUNTIME_WRITER_COMPOSE_INPUT_CHANGED',
    'EXISTING_RUNTIME_WRITER_FREEZE_FAILED',
    'EXISTING_RUNTIME_WRITER_IDENTITY_CHANGED',
    'EXISTING_RUNTIME_WRITER_INSTANCE_DUPLICATED',
    'EXISTING_RUNTIME_WRITER_INVENTORY_INCOMPLETE',
    'EXISTING_RUNTIME_WRITER_LIVE_SOURCE_CHANGED',
    'EXISTING_RUNTIME_WRITER_PACKAGE_CHANGED',
    'EXISTING_RUNTIME_WRITER_POSTCONDITION_FAILED',
    'EXISTING_WRITER_RELEASE_REFUSED',
    'GATE_EXECUTION_BUSY',
    'GATE_EXECUTION_LOCK_UNAVAILABLE',
    'GATE_STORAGE_UNAVAILABLE',
    'WORKER_STOP_ATTEMPT_BINDING_REQUIRED',
    'WORKER_STOP_FREEZE_CHANGED',
    'WORKER_STOP_FROZEN_WRITERS_REQUIRED',
    'WORKER_STOP_GRACEFUL_STOP_TIMEOUT',
    'WORKER_STOP_INCOMPLETE_STOP',
    'WORKER_STOP_INSTANCE_RESTARTED_OR_CHANGED',
    'WORKER_STOP_LEGACY_AUXILIARY_WRITER_ENABLED',
    'WORKER_STOP_LEGACY_CONFIGURATION_CHANGED',
    'WORKER_STOP_LEGACY_EXIT_MISMATCH',
    'WORKER_STOP_LEGACY_IDENTITY_REQUIRED',
    'WORKER_STOP_LEGACY_INSTANCE_CHANGED',
    'WORKER_STOP_LEGACY_PROFILE_CHANGED',
    'WORKER_STOP_LEGACY_TRANSITION_NOT_AUTHORIZED',
    'WORKER_STOP_SIGNAL_ATTEMPT_ALREADY_STARTED',
    'WORKER_STOP_SIGNAL_RECEIPT_REQUIRED',
    'WORKER_STOP_STOP_PREDATES_SIGNAL',
    'WORKER_STOP_STOP_SIGNAL_UNSUPPORTED',
    'WORKER_STOP_TERM_EXIT_MISMATCH',
    'WRITER_CUSTODY_ALL_WRITERS_MUST_BE_FROZEN',
    'WRITER_CUSTODY_CLAIM_RESULT_INVALID',
    'WRITER_CUSTODY_CLIENT_RESULT_INVALID',
    'WRITER_CUSTODY_COMPONENTS_INCOMPLETE',
    'WRITER_CUSTODY_CUSTODY_CHANGED',
    'WRITER_CUSTODY_CUSTODY_NOT_RELEASED',
    'WRITER_CUSTODY_DATABASE_CHANGED',
    'WRITER_CUSTODY_DATABASE_NOT_QUIESCENT',
    'WRITER_CUSTODY_DATABASE_PIN_REQUIRED',
    'WRITER_CUSTODY_DATABASE_RESULT_INVALID',
    'WRITER_CUSTODY_DATABASE_UNAVAILABLE',
    'WRITER_CUSTODY_DUPLICATE_INSTANCE',
    'WRITER_CUSTODY_FREEZE_CHANGED',
    'WRITER_CUSTODY_GRACEFUL_STOP_REQUIRED',
    'WRITER_CUSTODY_IMAGE_CHANGED',
    'WRITER_CUSTODY_INSTANCE_CHANGED',
    'WRITER_CUSTODY_NETWORK_IDENTITY_INVALID',
    'WRITER_CUSTODY_NETWORK_IDENTITY_REQUIRED',
    'WRITER_CUSTODY_PACKAGE_BINDING_REQUIRED',
    'WRITER_CUSTODY_PINNED_IDS_REQUIRED',
    'WRITER_CUSTODY_READ_FAILED',
    'WRITER_CUSTODY_SCHEMA_CHANGED',
    'WRITER_CUSTODY_SCHEMA_UNEXPECTED',
    'WRITER_CUSTODY_SHARED_NETWORK_IDENTITY',
    'WRITER_CUSTODY_STOP_CHANGED',
    'WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT',
    'WRITER_CUSTODY_UNRESOLVED_DURABLE_CLAIM',
    'WRITER_CUSTODY_WORKER_TRANSITION_CUSTODY_CHANGED',
    "UNCLASSIFIED_REFUSAL",
}
HEX = re.compile(r"[0-9a-f]{64}\Z")
ATTEMPT = re.compile(r"[0-9a-f]{32}\Z")
CONTEXT_FIELDS = {"version", "phase", "manifest_sha256", "package_sha256", "comment_id", "attempt_id"}


class ReceiptError(RuntimeError):
    """Static fail-closed evidence refusal, including failed durable storage."""

    def __init__(self):
        super().__init__("FAILURE_RECEIPT_UNAVAILABLE")


def _require(value):
    if not value:
        raise ReceiptError()


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _directory(directory):
    directory = Path(directory)
    _require(directory.is_absolute() and directory == directory.resolve())
    info = directory.lstat()
    _require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and stat.S_IMODE(info.st_mode) == 0o700)
    return directory


def _unique(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def _json(data):
    return json.loads(data, object_pairs_hook=_unique)


def _read(path):
    before = path.lstat()
    _require(stat.S_ISREG(before.st_mode) and before.st_uid == 0 and before.st_nlink == 1
             and stat.S_IMODE(before.st_mode) == 0o600 and before.st_size <= 65536)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        opened = os.fstat(stream.fileno())
        _require((opened.st_dev, opened.st_ino) == (before.st_dev, before.st_ino)
                 and stat.S_ISREG(opened.st_mode) and opened.st_uid == 0 and opened.st_nlink == 1
                 and stat.S_IMODE(opened.st_mode) == 0o600 and opened.st_size <= 65536)
        data = stream.read(65537)
    _require(len(data) <= 65536)
    return data


def _write(path, value):
    _directory(path.parent)
    data = _canonical(value)
    _require(len(data) <= 65536)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    return {"path": str(path), "sha256": sha256(data).hexdigest()}


def _context(value):
    _require(isinstance(value, dict) and set(value) == CONTEXT_FIELDS)
    _require(type(value["version"]) is int and value["version"] == 1 and value["phase"] in PHASES)
    _require(all(isinstance(value[key], str) and HEX.fullmatch(value[key])
                 for key in ("manifest_sha256", "package_sha256")))
    _require(type(value["comment_id"]) is int and value["comment_id"] > 0)
    _require(isinstance(value["attempt_id"], str) and ATTEMPT.fullmatch(value["attempt_id"]))
    return value


def create_context(directory, *, phase, manifest_sha256, package_sha256, comment_id, attempt_id):
    try:
        directory = _directory(directory)
        value = _context(dict(version=1, phase=phase, manifest_sha256=manifest_sha256,
                              package_sha256=package_sha256, comment_id=comment_id, attempt_id=attempt_id))
        path = directory / CONTEXT_NAME
        _write(path, value)
        return path
    except Exception:
        raise ReceiptError() from None


def _timestamp(value):
    _require(isinstance(value, str) and len(value) < 40)
    parsed = datetime.fromisoformat(value)
    _require(parsed.tzinfo == UTC and parsed.isoformat() == value)
    return parsed


def _observations(value):
    _require(isinstance(value, dict) and set(value) <= {"counts", "identities", "returncode", "observed_state", "observation_index", "observed_at", "signal", "signal_sent_at", "signal_status", "observation_basis"})
    _require("observation_index" not in value or type(value["observation_index"]) is int and value["observation_index"] in (1, 2))
    _require("observation_basis" not in value or value["observation_basis"] in {"DATABASE_SNAPSHOT", "AFTER_GATE_REFUSAL"})
    _require("signal_status" not in value or value["signal_status"] in {"STARTED", "SENT"})
    _require("signal" not in value or value["signal"] in {"INT", "TERM"})
    if "signal_sent_at" in value:
        _timestamp(value["signal_sent_at"])
    if "observed_at" in value:
        _timestamp(value["observed_at"])
    counts = value.get("counts", {})
    _require(isinstance(counts, dict) and set(counts) <= COUNTERS)
    _require(all(type(n) is int and 0 <= n <= 2**63-1 for n in counts.values()))
    _require("returncode" not in value or type(value["returncode"]) is int and -255 <= value["returncode"] <= 255)
    _require("observed_state" not in value or value["observed_state"] in STATES)
    rows = value.get("identities", [])
    _require(isinstance(rows, list) and len(rows) <= 8)
    for row in rows:
        _require(isinstance(row, dict) and set(row) <= {"id_sha256", "image_sha256", "configuration_sha256",
                    "running", "paused", "restarting", "oom_killed", "exit_code", "restart_count"})
        _require({"id_sha256", "image_sha256"} <= set(row))
        for key, item in row.items():
            if key.endswith("sha256"):
                _require(isinstance(item, str) and HEX.fullmatch(item))
            elif key in {"running", "paused", "restarting", "oom_killed"}:
                _require(type(item) is bool)
            else:
                _require(type(item) is int and 0 <= item <= 2**63-1)


def verify_reference(ref, *, expected_directory, expected_phase, expected_manifest_sha256,
                     expected_package_sha256, expected_comment_id, expected_attempt_id):
    try:
        directory = _directory(expected_directory)
        _require(isinstance(ref, dict) and set(ref) == {"path", "sha256"})
        _require(ref["path"] == str(directory / RECEIPT_NAME))
        _require(_json(_read(directory / REFERENCE_NAME)) == ref)
        raw = _read(directory / RECEIPT_NAME)
        _require(sha256(raw).hexdigest() == ref["sha256"])
        value = _json(raw)
        _require(isinstance(value, dict) and set(value) == CONTEXT_FIELDS | {
            "guard_code", "substep", "component", "exception_type", "observations", "started_at", "failed_at"})
        context = _context({key: value[key] for key in CONTEXT_FIELDS})
        _require(context == _context(dict(version=1, phase=expected_phase,
             manifest_sha256=expected_manifest_sha256, package_sha256=expected_package_sha256,
             comment_id=expected_comment_id, attempt_id=expected_attempt_id)))
        _require(context == _context(_json(_read(directory / CONTEXT_NAME))))
        _require(value["guard_code"] in GUARD_CODES and value["substep"] in SUBSTEPS)
        _require(value["exception_type"] in EXCEPTION_TYPES)
        _require(value["component"] is None or value["component"] in COMPONENTS)
        _require(_timestamp(value["failed_at"]) >= _timestamp(value["started_at"]))
        _observations(value["observations"])
        return value
    except Exception:
        raise ReceiptError() from None


class Recorder:
    def __init__(self, directory, context):
        self.directory, self.context = directory, context
        self.substep, self.component = "preflight", None
        self.observations = {}
        self.started_at = datetime.now(UTC).isoformat()
        self.reference = None
        self.persistence_failed = False

    @classmethod
    def from_context(cls, directory, *, phase, package_sha256, comment_id):
        try:
            directory = _directory(directory)
            supplied = os.environ.get(ENVIRONMENT)
            if supplied is None:
                create_context(directory, phase=phase, manifest_sha256=package_sha256,
                               package_sha256=package_sha256, comment_id=comment_id,
                               attempt_id=secrets.token_hex(16))
            else:
                _require(supplied == str(directory / CONTEXT_NAME))
            context = _context(_json(_read(directory / CONTEXT_NAME)))
            _require(context["phase"] == phase and context["package_sha256"] == package_sha256
                     and context["comment_id"] == comment_id)
            for name in (RECEIPT_NAME, REFERENCE_NAME):
                _require(not (directory / name).exists() and not (directory / name).is_symlink())
            return cls(directory, context)
        except Exception:
            raise ReceiptError() from None

    def enter(self, substep, component=None):
        _require(substep in SUBSTEPS and (component is None or component in COMPONENTS))
        if self.reference is None:
            self.substep, self.component = substep, component
            self.observations = {}

    def observe(self, *, counts=None, rows=None, returncode=None, observed_state=None, observation_index=None, signal=None, signal_sent_at=None, signal_status=None, observation_basis=None):
        if self.reference is not None:
            return
        value = dict(self.observations)
        if observation_index is not None:
            if value.get("observation_index") != observation_index:
                for key in ("counts", "observed_at", "returncode"):
                    value.pop(key, None)
            value["observation_index"] = observation_index
        if signal_status is not None:
            value["signal_status"] = signal_status
        if signal is not None:
            value["signal"] = signal
        if signal_sent_at is not None:
            value["signal_sent_at"] = signal_sent_at
        if observation_basis is not None:
            value["observation_basis"] = observation_basis
        if counts is not None:
            value["counts"] = dict(counts)
            value["observed_at"] = datetime.now(UTC).isoformat()
        if returncode is not None:
            value["returncode"] = returncode
        if observed_state is not None:
            value["observed_state"] = observed_state
        if rows is not None:
            projected = []
            for row in rows:
                if not isinstance(row, dict) or not all(type(row.get(key)) is str for key in ("Id", "Image")):
                    continue
                state = row.get("State", {})
                state = state if isinstance(state, dict) else {}
                item = {"id_sha256": sha256(str(row["Id"]).encode()).hexdigest(),
                        "image_sha256": sha256(str(row["Image"]).encode()).hexdigest()}
                configuration = {key: row.get(key) for key in ("Config", "HostConfig", "Mounts")}
                if isinstance(configuration["Mounts"], list):
                    configuration["Mounts"] = sorted(configuration["Mounts"], key=lambda mount: sha256(_canonical(mount)).hexdigest())
                item["configuration_sha256"] = sha256(_canonical(configuration)).hexdigest()
                for source, target in (("Running", "running"), ("Paused", "paused"),
                                       ("Restarting", "restarting"), ("OOMKilled", "oom_killed"), ("ExitCode", "exit_code")):
                    observed = state.get(source)
                    if (source == "ExitCode" and type(observed) is int and 0 <= observed <= 2**63-1
                            or source != "ExitCode" and type(observed) is bool):
                        item[target] = observed
                restart_count = row.get("RestartCount")
                if type(restart_count) is int and 0 <= restart_count <= 2**63-1:
                    item["restart_count"] = restart_count
                projected.append(item)
            value["identities"] = projected
        _observations(value)
        self.observations = value

    def record(self, exc):
        if isinstance(exc, ReceiptError) or self.persistence_failed:
            raise ReceiptError()
        try:
            if self.reference is not None:
                verify_reference(self.reference, expected_directory=self.directory,
                    **{"expected_" + key: self.context[key] for key in CONTEXT_FIELDS - {"version"}})
                return self.reference
            code = exc.args[0] if len(exc.args) == 1 and type(exc.args[0]) is str else None
            code = code if code in GUARD_CODES else "UNCLASSIFIED_REFUSAL"
            exception_type = type(exc).__name__
            exception_type = exception_type if exception_type in EXCEPTION_TYPES else "OTHER_EXCEPTION"
            if exception_type == "CommandRefused":
                returncode = getattr(exc, "returncode", None)
                if type(returncode) is int and -255 <= returncode <= 255:
                    self.observe(returncode=returncode)
            reference = _write(self.directory / RECEIPT_NAME, {
                **self.context, "guard_code": code, "substep": self.substep, "component": self.component,
                "exception_type": exception_type, "observations": self.observations,
                "started_at": self.started_at, "failed_at": datetime.now(UTC).isoformat()})
            _write(self.directory / REFERENCE_NAME, reference)
            self.reference = reference
            return self.reference
        except Exception:
            self.persistence_failed = True
            raise ReceiptError() from None
