"""CI-only composed proof of the existing seven-writer maintenance mechanism.

Run in a disposable root controller on the existing CI02 Docker daemon, under
its worker lock. Native writer images/entrypoints and sealed baseline source
files are supplied privately. Only the GitHub authorization boundary is a
synthetic fixture; Docker, PostgreSQL, signals, custody, overlays and gate are
real. This program cannot authorize a production operation.
"""
import argparse
import base64
from datetime import UTC, datetime
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
LABEL = 'io.andy.ci.maintenance-transition'
PREFIX = 'andy-maintenance-transition-'
PG_IMAGE = 'pgvector/pgvector@sha256:484e838076e04939d27d3e176e91c86eea96236126023be8d3059761122e579f'
SCHEMA = '0067_vector_lock_order'
CASES = {'positive', 'initial_unknown_client', 'worker_residual_client'}


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path = Path(path)
    with path.open('x', encoding='utf-8') as stream:
        os.chmod(path, 0o600)
        json.dump(value, stream, sort_keys=True, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())


def read(path):
    return json.loads(Path(path).read_bytes())


def command(args, *, input=None, timeout=120):
    result = subprocess.run([str(v) for v in args], input=input, capture_output=True, timeout=timeout)
    # Child streams can contain settings and connection strings. Never echo them.
    require(result.returncode == 0, 'PROOF_COMMAND_REFUSED')
    return result.stdout


def inspect(container):
    return json.loads(command(['docker', 'inspect', container]))[0]


def owned(row, run_id):
    return row['Config'].get('Labels', {}).get(LABEL) == run_id and row['Name'].lstrip('/').startswith(PREFIX + run_id + '-')


def boundary(config):
    require(os.geteuid() == 0 and os.environ.get('ANDY_CI_PROOF_ONLY') == '1', 'CI_ROOT_CONTROLLER_REQUIRED')
    require(re.fullmatch('[0-9a-f]{16}', config['run_id']) is not None, 'FIXTURE_ID_INVALID')
    require(config['case'] in CASES, 'FIXTURE_CASE_INVALID')
    require(command(['docker', 'info', '--format', '{{.Name}}']).decode().strip() == 'ci02', 'CI_DAEMON_REQUIRED')
    base = Path(config['directory'])
    require(base.is_absolute() and base.name == PREFIX + config['run_id']
            and base.parent == Path('/srv/andy-ci/work') and not base.is_symlink(), 'CI_DIRECTORY_REQUIRED')
    require(command(['git', '-C', ROOT, 'rev-parse', 'HEAD']).decode().strip() == config['sha'], 'SOURCE_SHA_CHANGED')
    require(not command(['git', '-C', ROOT, 'status', '--porcelain', '--untracked-files=no']), 'SOURCE_TREE_CHANGED')
    return base


def native_environment(name, participants):
    # These are fresh, isolated fixture values, never copied from a live Env.
    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip('=')
    env = {'DATABASE_URL': 'postgresql+psycopg://andy_fixture@postgres/andy_fixture',
           'PYTHONDONTWRITEBYTECODE': '1', 'ADMIN_TOKEN': secrets.token_hex(32),
           'INTERNAL_INGRESS_HMAC_SECRET': secrets.token_hex(32),
           'PROVIDER_AUTHORIZATION_KEY_B64URL': key,
           'WORKER_POLL_INTERVAL_SECONDS': '3600',
           'CONVERSATION_VECTOR_INTERVAL_SECONDS': '3600',
           'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1',
           'ARTIFACT_STORE_ROOT': '/fixture-data/artifacts',
           'WHATSAPP_MEDIA_STORE_ROOT': '/fixture-data/media',
           'GOOGLE_CONTACTS_ENABLED': str('contacts-cycle' in participants).lower(),
           'CONVERSATION_CONTEXT_ENABLED': str('conversation-context-cycle' in participants).lower(),
           'CONVERSATION_VECTOR_ENABLED': str('vector-cycle' in participants).lower(),
           'WHATSAPP_VOICE_BACKFILL_ENABLED': str('voice-backfill' in participants).lower()}
    if name == 'artifact-worker':
        env.update(ARTIFACT_UNDERSTANDING_ENABLED='true', ARTIFACT_STORE_ENABLED='true')
    if name in {'maestro', 'neutral-ingress'}:
        env.update(ADMIN_AUTH_ENABLED='false', MAESTRO_HTTPS_LISTENER_ENABLED='true',
                   MAESTRO_RELAY_INGRESS_ENABLED=str(name == 'maestro').lower(),
                   INTEGRATION_INGRESS_ENABLED=str(name == 'neutral-ingress').lower(),
                   MAESTRO_HTTPS_BIND_HOST='127.0.0.1', MAESTRO_HTTPS_PORT='18104',
                   MAESTRO_HTTPS_CERTFILE='/run/tls/server.crt' if name == 'maestro' else '/run/maestro/tls.crt',
                   MAESTRO_HTTPS_KEYFILE='/run/tls/server.key' if name == 'maestro' else '/run/maestro/tls.key')
    if name == 'maestro':
        env['MAESTRO_DATABASE_URL_FILE'] = '/run/secrets/database_url'
    return env


def mount(source, target, read_only=True):
    return {'type': 'bind', 'source': str(source), 'target': target, 'read_only': read_only,
            'bind': {'create_host_path': False}}


def pg_snapshot(database):
    custody = load('existing_writer_custody')
    return custody.database_snapshot(database)


def wait_until(probe, timeout, code):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if probe():
            return
        time.sleep(0.5)
    raise RuntimeError(code)


def verify_profile(container, profile, launch, group=None):
    row = inspect(container)
    require(row['State']['Running'] and row['Image'] == launch, 'WRITER_IMAGE_OR_STATE_CHANGED')
    host = row['HostConfig']
    require(row['Config']['User'] == profile['user']
            and (host.get('CapAdd') or []) == profile['cap_add']
            and (host.get('CapDrop') or []) == profile['cap_drop']
            and (host.get('SecurityOpt') or []) == profile['security_opt']
            and host['ReadonlyRootfs'] == profile['read_only']
            and sorted(map(int, host.get('GroupAdd') or [])) == sorted(profile['groups'] + ([] if group is None else [group])),
            'WRITER_SECURITY_PROFILE_CHANGED')
    status = command(['docker', 'exec', container, 'cat', '/proc/1/status']).decode()
    fields = {k: v.strip() for k, v in (line.split(':', 1) for line in status.splitlines() if ':' in line)}
    user = profile['user'].split(':')
    require(all(int(v) == int(user[0]) for v in fields['Uid'].split())
            and all(int(v) == int(user[1] if len(user) > 1 else user[0]) for v in fields['Gid'].split()), 'WRITER_KERNEL_ID_CHANGED')
    require({key: fields[key] for key in profile['expected_caps']} == profile['expected_caps'], 'WRITER_KERNEL_CAPABILITIES_CHANGED')
    if group is not None:
        require(group in map(int, fields['Groups'].split()), 'WRITER_KERNEL_GROUP_MISSING')
    return {'container_sha256': sha256(row['Id'].encode()).hexdigest(),
            'image': row['Image'], 'kernel_profile_verified': True}


def native_ready(container, name):
    row = inspect(container)
    require(row['State']['Running'] and row['RestartCount'] == 0, 'NATIVE_WRITER_START_FAILED')
    ports = {'api': 18100, 'internal-ingress': 18102, 'neutral-ingress': 18101, 'maestro': 18104, 'vector': 18109}
    if name not in ports:
        return True
    code = 'import socket;s=socket.create_connection(("127.0.0.1",' + str(ports[name]) + '),1);s.close()'
    result = subprocess.run(['docker', 'exec', container, 'python', '-c', code], capture_output=True)
    return result.returncode == 0


def setup(config):
    base = boundary(config)
    inventory, native, image_map = read(config['inventory']), read(config['native']), read(config['image_map'])
    writer = load('existing_writer_release')
    profiles = {p['name']: p for p in inventory['profiles']}
    require(set(profiles) == set(writer.writers.COMPONENTS) == set(native['profiles']), 'SEVEN_PROFILES_REQUIRED')
    provenance = load('prove_shared_gate_profiles')
    images = {name: provenance.image_provenance(profile, image_map) for name, profile in profiles.items()}
    prefix = PREFIX + config['run_id']
    network = prefix + '-network'
    command(['docker', 'network', 'create', '--internal', '--label', LABEL + '=' + config['run_id'], network])
    data = base / 'data'
    data.mkdir(mode=0o755)
    database = command(['docker', 'run', '-d', '--name', prefix + '-postgres', '--label', LABEL + '=' + config['run_id'],
                        '--network', network, '--network-alias', 'postgres', '--tmpfs', '/var/lib/postgresql/data:rw',
                        '-e', 'POSTGRES_USER=andy_fixture', '-e', 'POSTGRES_DB=andy_fixture',
                        '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', PG_IMAGE]).decode().strip()
    wait_until(lambda: subprocess.run(['docker', 'exec', database, 'pg_isready', '-U', 'andy_fixture', '-d', 'andy_fixture'], capture_output=True).returncode == 0,
               45, 'FIXTURE_DATABASE_NOT_READY')
    # Canonical Alembic creates all tables/extensions; no stamp or minimal schema.
    envfile = base / 'migration.env'
    env = native_environment('migration', [])
    envfile.write_text(''.join(k + '=' + v + '\n' for k, v in env.items()))
    envfile.chmod(0o600)
    command(['docker', 'run', '--rm', '--name', prefix + '-migration', '--label', LABEL + '=' + config['run_id'],
             '--network', network, '--env-file', envfile, '--mount', 'type=bind,src=' + str(ROOT) + ',dst=/proof-source,readonly',
             '--workdir', '/proof-source', '--entrypoint', 'python', images['api']['launch_image'],
             '-m', 'alembic', 'upgrade', SCHEMA], timeout=240)
    require(pg_snapshot(database)['revision'] == SCHEMA, 'CANONICAL_SCHEMA_NOT_CREATED')
    names, source_hashes = {}, {}
    for name, profile in profiles.items():
        folder = base / name
        folder.mkdir(mode=0o755)
        localdata = data / name
        localdata.mkdir(mode=0o755)
        volumes = [mount(localdata, '/fixture-data', False)]
        spec = native['profiles'][name]
        require(spec['entrypoint'] is None and isinstance(spec['command'], list), 'NATIVE_ENTRYPOINT_REQUIRED')
        source_hashes[name] = {}
        for relative, expected in spec['sources'].items():
            require(relative in writer.writers.COMPONENTS[name], 'BASELINE_SOURCE_UNEXPECTED')
            source = Path(config['sources']) / name / relative
            require(source.is_file() and not source.is_symlink() and digest(source) == expected, 'BASELINE_SOURCE_CHANGED')
            target = '/runner.py' if relative == 'runner.py' else '/app/' + relative
            volumes.append(mount(source, target))
            source_hashes[name][relative] = expected
        require(set(spec['sources']) == set(writer.writers.COMPONENTS[name]), 'BASELINE_SOURCE_INCOMPLETE')
        env = native_environment(name, profile['participants'])
        if name in {'maestro', 'neutral-ingress'}:
            cert, key = folder / 'server.crt', folder / 'server.key'
            command(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=localhost',
                     '-addext', 'subjectAltName=IP:127.0.0.1', '-keyout', key, '-out', cert])
            uid = int(profile['user'].split(':')[0])
            os.chown(key, uid, uid)
            key.chmod(0o600)
            cert.chmod(0o644)
            volumes.extend([mount(cert, env['MAESTRO_HTTPS_CERTFILE']), mount(key, env['MAESTRO_HTTPS_KEYFILE'])])
        if name == 'maestro':
            url = folder / 'database-url'
            url.write_text(env['DATABASE_URL'] + '\n')
            os.chown(url, 10001, 10001)
            url.chmod(0o600)
            volumes.append(mount(url, '/run/secrets/database_url'))
        service = {'image': images[name]['launch_image'], 'container_name': prefix + '-' + name,
                   'user': profile['user'], 'command': spec['command'], 'working_dir': spec['working_dir'],
                   'restart': 'unless-stopped', 'read_only': profile['read_only'], 'environment': env,
                   'labels': {LABEL: config['run_id']}, 'volumes': volumes, 'networks': {'fixture': {}},
                   'tmpfs': ['/tmp:rw,nosuid,nodev'], 'healthcheck': {'disable': True}}
        for key in ('cap_add', 'cap_drop', 'security_opt'):
            if profile[key]:
                service[key] = profile[key]
        if profile['groups']:
            service['group_add'] = list(map(str, profile['groups']))
        model = {'services': {name: service}, 'networks': {'fixture': {'external': True, 'name': network}}}
        compose = folder / 'compose.json'
        write(compose, model)
        command(['docker', 'compose', '--project-name', prefix, '-f', compose, 'up', '-d', '--no-deps', '--no-build', '--pull', 'never', name])
        names[name] = service['container_name']
        wait_until(lambda: native_ready(names[name], name), 90, 'NATIVE_WRITER_NOT_READY')
    ids = {name: inspect(value)['Id'] for name, value in names.items()}
    before = {name: verify_profile(ids[name], profile, images[name]['engine_image_id']) for name, profile in profiles.items()}
    worker_ip = inspect(ids['worker'])['NetworkSettings']['Networks'][network]['IPAddress']
    wait_until(lambda: any(c['address'] == worker_ip and c['idle'] and not c['transaction'] for c in pg_snapshot(database)['clients']),
               30, 'REAL_WORKER_DATABASE_CONNECTION_REQUIRED')
    time.sleep(2)
    package = base / 'maintenance'
    writer.prepare(root=ROOT, inventory=ids, gate_directory=base / 'gate', output=package,
                   database_container=database, legacy_worker_id=ids['worker'], gate_gid=inventory['group_gid'])
    prepared, state = writer.check(package)
    require(prepared['participants'] == inventory['expected_roster'], 'NATIVE_PARTICIPANT_ROSTER_CHANGED')
    if config['case'] != 'positive':
        net = network if config['case'] == 'initial_unknown_client' else 'container:' + ids['worker']
        # Intentional residual connection outside worker PID1: a negative fixture,
        # never an assertion about the fourth production refusal.
        script = 'import os,time,psycopg; c=psycopg.connect(os.environ["DATABASE_URL"].replace("postgresql+psycopg:","postgresql:")); c.autocommit=True; c.execute("SELECT 1"); time.sleep(600)'
        helper = command(['docker', 'run', '-d', '--name', prefix + '-injected-client', '--label', LABEL + '=' + config['run_id'],
                          '--network', net, '--env-file', envfile, '--entrypoint', 'python', images['api']['launch_image'], '-c', script]).decode().strip()
        wait_until(lambda: pg_snapshot(database)['clients'] and inspect(helper)['State']['Running'], 10, 'INJECTED_CLIENT_NOT_RUNNING')
        time.sleep(2)
    return {'ids': ids, 'database': database, 'network': network, 'images': images,
            'sources': source_hashes, 'before': before, 'worker_address': worker_ip,
            'baseline_snapshot': pg_snapshot(database)}


def child(config):
    base = boundary(config)
    writer = load('existing_writer_release')
    directory = base / 'maintenance'
    with writer.runtime.locked(directory):
        package, state = writer.check(directory)
        require(package['sha'] == config['sha'] and state['state'] == 'PREPARED', 'CI_PACKAGE_BINDING_INVALID')
        for item in package['components']:
            require(owned(inspect(item['baseline_id']), config['run_id']), 'CI_WRITER_OWNERSHIP_REQUIRED')
        require(owned(inspect(package['database_container_id']), config['run_id']), 'CI_DATABASE_OWNERSHIP_REQUIRED')
        network = json.loads(command(['docker', 'network', 'inspect', PREFIX + config['run_id'] + '-network']))[0]
        require(network['Internal'] and network.get('Labels', {}).get(LABEL) == config['run_id'], 'CI_INTERNAL_NETWORK_REQUIRED')
        recorder = writer.failure_receipt.Recorder.from_context(directory, phase='maintenance_apply',
            package_sha256=state['package_sha256'], comment_id=123)
        result = writer._execute_prepared_transition('maintenance_apply', package=package, state=state,
            directory=directory, comment_id=123, recorder=recorder)
        print(json.dumps(result))


def transition(config, setup_receipt):
    base = Path(config['directory'])
    maintenance = base / 'maintenance'
    writer, intervention, window = load('existing_writer_release'), load('existing_intervention'), load('execute_existing_window')
    package_hash = digest(maintenance / 'package.json')
    manifest = {'maintenance': {'directory': str(maintenance), 'sha256': package_hash}}
    manifest_hash = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    attempt = secrets.token_hex(16)
    context = writer.failure_receipt.create_context(maintenance, phase='maintenance_apply', manifest_sha256=manifest_hash,
        package_sha256=package_hash, comment_id=123, attempt_id=attempt)
    approval = {'manifest_sha256': manifest_hash, 'operation': 'maintenance_apply', 'approval_ref': 'c' * 64,
                'comment_id': 123, 'inputs': {}}
    directory = base / 'intervention'
    directory.mkdir(mode=0o700)
    (directory / 'approvals').mkdir(mode=0o700)
    approval_file = directory / 'approvals/maintenance_apply.json'
    write(approval_file, approval)
    row = {'phase': 'maintenance_apply', 'status': 'UNCERTAIN', 'receipt': {}, 'attempt_id': attempt,
           'input_sha256': digest(approval_file)}
    env = dict(os.environ, ANDY_OPERATION_FAILURE_CONTEXT=str(context))
    error = None
    try:
        result = intervention.command([sys.executable, __file__, '--execute', base / 'config.json'], env)
    except intervention.ChildRefused as exc:
        error = exc
    state = read(maintenance / 'state.json')
    signals_path = maintenance / 'stop-attempt.json'
    signals = read(signals_path)['signals'] if signals_path.exists() else []
    snapshot = pg_snapshot(setup_receipt['database'])
    require(snapshot['revision'] == SCHEMA, 'SCHEMA_CHANGED_DURING_MAINTENANCE_PROOF')
    if config['case'] == 'positive':
        require(error is None and result == {'status': 'APPLIED', 'schema': 'UNCHANGED'}
                and state['state'] == 'APPLIED', 'COMPOSED_POSITIVE_TRANSITION_REFUSED')
        require(len(signals) == 7 and [s['signal'] for s in signals] == ['INT'] + ['TERM'] * 6, 'SIGNAL_SEQUENCE_CHANGED')
        require(read(maintenance / 'stopped-custody-proof.json')['safe'] is True, 'FINAL_CUSTODY_REQUIRED')
        package = read(maintenance / 'package.json')
        writer.gate_access.join_operator_group(package)
        from attention_router.infrastructure.maintenance_gate import MaintenanceGate
        gate = MaintenanceGate(package['gate_directory'], **writer.gate_access.policy(package))
        status = gate.status()
        binding = read(maintenance / 'maintenance-binding.json')
        require(status['active'] == 0 and status['uncertain'] == 0 and status['missing'] == []
                and status['window'] == binding['window'], 'REAL_GATE_HOLD_REQUIRED')
        inventory = read(config['inventory'])
        final = {p['name']: verify_profile(PREFIX + config['run_id'] + '-' + p['name'], p,
                    setup_receipt['images'][p['name']]['engine_image_id'], inventory['group_gid']) for p in inventory['profiles']}
        return {'status': 'PASS', 'transition': 'APPLIED', 'profile_verification': final,
                'participants': binding['participants'], 'hold_sha256': digest(maintenance / 'maintenance-binding.json'),
                'stop_sha256': digest(signals_path), 'custody_sha256': digest(maintenance / 'stopped-custody-proof.json')}
    require(error is not None and state['state'] == 'FAILED' and state['attempts'][-1]['status'] == 'UNCONFIRMED', 'FAILED_TRANSITION_REQUIRED')
    intervention.capture_failure(manifest, manifest_hash, row, approval, error, context_ready=True)
    journal = intervention.new_state(manifest_hash)
    journal['apply'].append(row)
    writer.write(directory / 'state.json', journal)
    window.capture_intervention_failure(directory, manifest, manifest_hash, 'apply', attempt, window.WindowChildRefused(1))
    final = read(directory / 'window-failure.json')
    receipt = read(maintenance / 'failure-receipt.json')
    expected = 'WRITER_CUSTODY_UNKNOWN_DATABASE_CLIENT' if config['case'] == 'initial_unknown_client' else 'WRITER_CUSTODY_WORKER_TRANSITION_CUSTODY_CHANGED'
    require(row['failure_code'] == final['failure_code'] == receipt['guard_code'] == expected
            and final['diagnostic_status'] == 'ORIGIN_RECEIPT_VERIFIED', 'REFUSAL_ORIGIN_NOT_PROPAGATED')
    require(receipt['observations']['counts']['unknown_clients'] == 1, 'REFUSAL_COUNTER_NOT_PRESERVED')
    require(len(signals) == (0 if config['case'] == 'initial_unknown_client' else 1), 'SIGNAL_AFTER_REFUSAL')
    if signals:
        require(signals[0]['signal'] == 'INT', 'UNAUTHORIZED_PEER_SIGNAL')
        require(all(inspect(cid)['State']['Paused'] for name, cid in setup_receipt['ids'].items() if name != 'worker'), 'PEER_FREEZE_NOT_PRESERVED')
    require(not (maintenance / 'installed-receipt.json').exists() and not (base / 'gate').exists(), 'INSTALL_AFTER_REFUSAL')
    hashes = {str(p.relative_to(base)): digest(p) for p in (maintenance / 'state.json', maintenance / 'failure-receipt.json', directory / 'state.json', directory / 'window-failure.json')}
    time.sleep(2)
    require(all(digest(base / p) == value for p, value in hashes.items()), 'REFUSAL_JOURNAL_REPLAYED')
    return {'status': 'PASS', 'transition': 'FAILED', 'intervention': 'UNCERTAIN', 'window': 'REFUSED',
            'guard_code': expected, 'signals_sent': len(signals), 'receipt_hashes': hashes,
            'injection_is_not_a_production_cause_claim': True}


def cleanup(config):
    run_id = config['run_id']
    removed = []
    ids = command(['docker', 'ps', '-aq', '--filter', 'label=' + LABEL + '=' + run_id]).decode().split()
    for container in ids:
        row = inspect(container)
        require(owned(row, run_id), 'CLEANUP_OWNERSHIP_REFUSED')
        # Disposable CI cleanup is explicitly distinct from operational signals.
        command(['docker', 'rm', '-f', container])
        removed.append(sha256(container.encode()).hexdigest())
    network = PREFIX + run_id + '-network'
    listed = command(['docker', 'network', 'ls', '-q', '--filter', 'label=' + LABEL + '=' + run_id]).decode().split()
    for identity in listed:
        row = json.loads(command(['docker', 'network', 'inspect', identity]))[0]
        require(row['Name'] == network and not row['Containers'], 'CLEANUP_NETWORK_REFUSED')
        command(['docker', 'network', 'rm', identity])
    require(not command(['docker', 'ps', '-aq', '--filter', 'label=' + LABEL + '=' + run_id]).strip(), 'CLEANUP_INCOMPLETE')
    return {'status': 'COMPLETE', 'containers_removed_sha256': removed, 'network_removed': bool(listed)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--execute', type=Path)
    args = parser.parse_args()
    require(bool(args.config) != bool(args.execute), 'EXACTLY_ONE_MODE_REQUIRED')
    config = read(args.execute or args.config)
    if args.execute:
        child(config)
        return
    base = boundary(config)
    require(not (base / 'proof.json').exists(), 'PROOF_ALREADY_ATTEMPTED')
    receipt = {'version': 1, 'scope': 'PROOF_ONLY', 'production_authorization': False,
               'sha': config['sha'], 'case': config['case'], 'started_at': datetime.now(UTC).isoformat(),
               'harness_sha256': digest(__file__), 'inventory_sha256': digest(config['inventory']),
               'image_map_sha256': digest(config['image_map']), 'native_sha256': digest(config['native']),
               'authorization_fixture': {'comment_id': 123, 'github_verifier_invoked': False},
               'status': 'REFUSED'}
    try:
        prepared = setup(config)
        write(base / 'setup-receipt.json', prepared)
        receipt['result'] = transition(config, prepared)
        receipt['status'] = 'PASS'
    finally:
        receipt['cleanup'] = cleanup(config)
        receipt['finished_at'] = datetime.now(UTC).isoformat()
        write(base / 'proof.json', receipt)
    print(json.dumps({'status': receipt['status'], 'scope': 'PROOF_ONLY', 'case': config['case']}))


if __name__ == '__main__':
    try:
        main()
    except BaseException as error:
        # Preserve operational origin evidence privately, never exception payloads.
        code = 73 if type(error).__name__ == 'ReceiptError' else 1
        print(json.dumps({'status': 'REFUSED', 'code': 'CI_PROOF_REFUSED'}))
        raise SystemExit(code) from None
