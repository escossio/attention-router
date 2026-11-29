"""Disposable, network-free full-gate proof on explicitly supplied CI profiles.

The private inventory contains image digests and existing UID/capability policy,
never live environment variables or mounts. It is not a deployment inventory.
Only synthetic fixture mounts are accepted. Run on an existing CI worker under
its exclusive worker lock; this command cannot run on the production host.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import fcntl
from functools import lru_cache
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import runpy
import select
import shutil
import socket
import stat
import subprocess
import sys
import tarfile
import threading
import time
from uuid import uuid4


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def digest(path):
    with Path(path).open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


@lru_cache(maxsize=8)
def archive_digest(path):
    return digest(path)


def image_provenance(profile, image_map):
    """Bind legacy config IDs to containerd manifest IDs by actual OCI bytes."""
    canonical = profile['image']
    require(canonical in image_map['images'], 'IMAGE_MAPPING_REQUIRED')
    mapping = image_map['images'][canonical]
    require(set(mapping) == {'launch_image', 'archive'}, 'IMAGE_MAPPING_INVALID')
    launch = mapping['launch_image']
    with tarfile.open(mapping['archive'], 'r:') as archive:
        def blob(reference):
            require(reference.startswith('sha256:') and len(reference) == 71, 'DIGEST_INVALID')
            stream = archive.extractfile('blobs/sha256/' + reference.removeprefix('sha256:'))
            require(stream is not None, 'IMAGE_BLOB_MISSING')
            data = stream.read()
            require('sha256:' + sha256(data).hexdigest() == reference, 'IMAGE_BLOB_CHANGED')
            return json.loads(data)
        manifest = blob(launch)
        require(manifest['config']['digest'] == canonical, 'ORIGINAL_CONFIG_DIGEST_CHANGED')
        config = blob(canonical)
    actual = json.loads(subprocess.check_output(['docker', 'image', 'inspect', launch], text=True))[0]
    require(actual['Id'] in {canonical, launch}, 'LAUNCH_DESCRIPTOR_CHANGED')
    require(actual['RootFS']['Layers'] == config['rootfs']['diff_ids']
            and actual['Architecture'] == config['architecture']
            and actual['Os'] == config['os'], 'IMAGE_FILESYSTEM_CHANGED')
    return {'launch_image': launch, 'manifest_sha256': launch.removeprefix('sha256:'),
            'config_sha256': canonical.removeprefix('sha256:'),
            'archive_sha256': archive_digest(mapping['archive']), 'engine_image_id': actual['Id'],
            'rootfs_diff_ids': config['rootfs']['diff_ids'], 'rootfs_diff_ids_verified': True,
            'os_arch_verified': True}


def actor():
    """The container-side protocol executes the actual gate implementation."""
    gate_module = runpy.run_path('/app/attention_router/infrastructure/maintenance_gate.py')
    cls, error = gate_module['MaintenanceGate'], gate_module['GateError']
    config = json.loads(os.environ['PROOF_GATE_CONFIG'])
    contexts = {}
    # This watchdog exits only this synthetic fixture, never a live writer.
    threading.Thread(target=lambda: (time.sleep(240), os._exit(72)), daemon=True).start()

    def gate():
        return gate_module['configured_gate']()

    def dispatch(request):
        command = request['command']
        arguments = request.get('arguments', {})
        if command == 'identity':
            fields = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines() if ':' in line)
            return {'uid': os.geteuid(), 'gid': os.getegid(), 'groups': os.getgroups(),
                    'capabilities': {key: fields[key].strip() for key in
                                     ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb', 'NoNewPrivs')},
                    'source_sha256': digest('/app/attention_router/infrastructure/maintenance_gate.py')}
        if command == 'initialize':
            return cls.initialize('/fixture/gate', arguments['participants'], **config).status()
        if command == 'observe':
            for participant in arguments['participants']:
                gate().observe(participant)
            return gate().status()
        if command in ('status', 'request_drain'):
            return getattr(gate(), command)()
        if command == 'admit':
            context = gate().admission(arguments['participant'])
            admitted = context.__enter__()
            contexts[arguments['key']] = context
            return admitted
        if command == 'finish':
            context = contexts.pop(arguments['key'])
            exc = RuntimeError('SYNTHETIC_THREAD_FAILURE') if arguments.get('uncertain') else None
            context.__exit__(type(exc) if exc else None, exc, None)
            return gate().status()
        if command == 'cycles':
            for _ in range(arguments['count']):
                with gate().admission(arguments['participant']) as admitted:
                    require(admitted, 'ADMISSION_REFUSED')
            return gate().status()
        if command == 'read_atomic':
            count = 0
            deadline = time.monotonic() + arguments['seconds']
            while time.monotonic() < deadline:
                state = json.loads(Path('/fixture/gate/state.json').read_bytes())
                require(state['version'] == 2 and isinstance(state['active'], dict), 'PARTIAL_STATE_OBSERVED')
                count += 1
                time.sleep(.001)
            require(count >= 10, 'ATOMIC_READER_DID_NOT_RUN')
            return count
        if command == 'thread_error':
            errors = []
            def fail():
                try:
                    with gate().admission(arguments['participant']) as admitted:
                        require(admitted, 'ADMISSION_REFUSED')
                        raise RuntimeError('SYNTHETIC_THREAD_FAILURE')
                except RuntimeError:
                    errors.append(True)
            thread = threading.Thread(target=fail)
            thread.start()
            thread.join(5)
            require(not thread.is_alive() and errors == [True], 'THREAD_DID_NOT_FINISH')
            return gate().status()
        if command == 'verify_hold_begin':
            context = gate().verify_maintenance_hold(arguments['binding'])
            check = context.__enter__()
            check()
            contexts['hold'] = context
            return True
        if command == 'execute_begin':
            context = gate().execute_maintenance(arguments['binding'],
                operation='schema_apply', approval_ref='a' * 64, comment_id=1)
            check = context.__enter__()
            check()
            contexts['hold'] = context
            return True
        if command == 'hold_end':
            contexts.pop('hold').__exit__(None, None, None)
            return True
        if command in ('wait_drained', 'claim_maintenance', 'release_maintenance', 'resume'):
            return getattr(gate(), command)(**arguments)
        if command == 'metadata':
            result = {}
            for name in ('', 'control.lock', 'execution.lock', 'state.json'):
                info = (Path('/fixture/gate') / name).lstat()
                result[name or 'directory'] = {'uid': info.st_uid, 'gid': info.st_gid,
                    'mode': stat.S_IMODE(info.st_mode), 'inode': info.st_ino}
            return result
        if command == 'damage':
            # Available only in the disposable operator fixture, with no live mounts.
            path = Path('/fixture/gate') / arguments['target']
            action = arguments['action']
            if action == 'mode':
                path.chmod(arguments['value'])
            elif action == 'uid':
                os.chown(path, arguments['value'], -1)
            elif action == 'gid':
                os.chown(path, -1, arguments['value'])
            elif action in ('symlink', 'inode'):
                saved = path.with_name(path.name + '.saved')
                path.rename(saved)
                if action == 'symlink':
                    path.symlink_to(saved.name)
                else:
                    shutil.copy2(saved, path)
                    info = saved.stat()
                    os.chown(path, info.st_uid, info.st_gid)
            elif action == 'restore':
                saved = path.with_name(path.name + '.saved')
                os.replace(saved, path)
            else:
                raise RuntimeError('DAMAGE_ACTION_REFUSED')
            return True
        if command == 'cleanup':
            shutil.rmtree('/fixture/gate')
            return True
        raise RuntimeError('PROOF_COMMAND_REFUSED')

    for line in sys.stdin:
        request = json.loads(line)
        if request['command'] == 'exit':
            print(json.dumps({'ok': True, 'result': True}), flush=True)
            return
        if request['command'] == 'abandon':
            with gate().admission(request['arguments']['participant']) as admitted:
                require(admitted, 'ADMISSION_REFUSED')
                print(json.dumps({'ok': True, 'result': True}), flush=True)
                os._exit(23)
        try:
            result = dispatch(request)
            response = {'ok': True, 'result': result}
        except (error, OSError, ValueError, RuntimeError) as exc:
            response = {'ok': False, 'error': type(exc).__name__, 'reason': str(exc)}
        print(json.dumps(response, sort_keys=True), flush=True)


class Fixture:
    def __init__(self, profile, directory, inventory, run_id, source, image_map, *, group=True):
        self.profile = profile
        self.provenance = image_provenance(profile, image_map)
        self.name = 'gate-proof-' + run_id + '-' + profile['name']
        self.label = run_id
        self.log = (directory / (profile['name'] + '.stderr')).open('w')
        config = {key: inventory[key] for key in ('owner_uid', 'group_gid', 'allowed_uids')}
        args = ['docker', 'run', '--name', self.name, '--label', 'io.andy.gate-proof=' + run_id,
                '--network', 'none', '--restart', 'no', '--no-healthcheck', '--cpus', '1',
                '--memory', '256m', '--pids-limit', '64', '--user', profile['user'],
                '--entrypoint', 'python', '-i']
        for capability in profile['cap_drop']:
            args += ['--cap-drop', capability]
        for capability in profile['cap_add']:
            args += ['--cap-add', capability]
        for option in profile['security_opt']:
            args += ['--security-opt', option]
        if profile['read_only']:
            args += ['--read-only']
        for gid in [*profile['groups'], *([str(inventory['group_gid'])] if group else [])]:
            args += ['--group-add', str(gid)]
        args += ['--mount', f'type=bind,source={directory / "fixture"},target=/fixture',
                 '--mount', f'type=bind,source={Path(__file__).resolve()},target=/proof.py,readonly',
                 '-e', 'PYTHONDONTWRITEBYTECODE=1', '-e', 'PROOF_GATE_CONFIG=' + json.dumps(config),
                 '-e', 'ANDY_MAINTENANCE_GATE_DIR=/fixture/gate',
                 '-e', 'ANDY_MAINTENANCE_GATE_UID=' + str(inventory['owner_uid']),
                 '-e', 'ANDY_MAINTENANCE_GATE_GID=' + str(inventory['group_gid']),
                 '-e', 'ANDY_MAINTENANCE_GATE_ALLOWED_UIDS=' + ','.join(map(str, inventory['allowed_uids']))]
        if not profile.get('image_gate'):
            args += ['--mount', f'type=bind,source={source},target=/app/attention_router/infrastructure/maintenance_gate.py,readonly']
        args += [self.provenance['launch_image'], '/proof.py', '--actor']
        self.process = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self.log, text=True, bufsize=1)
        self.identity = self.call('identity')
        require(self.identity['source_sha256'] == digest(source), 'IMAGE_GATE_SOURCE_MISMATCH')
        ids = profile['user'].split(':')
        uid = int(ids[0])
        gid = int(ids[1]) if len(ids) == 2 else uid
        groups = [str(value) for value in profile['groups']]
        if group:
            groups.append(str(inventory['group_gid']))
        require(self.identity['uid'] == uid and self.identity['gid'] == gid, 'KERNEL_IDENTITY_CHANGED')
        require({gid, *self.identity['groups']} == {gid, *map(int, groups)}, 'KERNEL_GROUPS_CHANGED')
        if profile.get('expected_caps') is not None:
            require(self.identity['capabilities'] == profile['expected_caps'], 'KERNEL_CAPABILITIES_CHANGED')
        live = self.inspect()
        require(live['Image'] in {profile['image'], self.provenance['launch_image']}
                and live['Config']['User'] == profile['user'], 'PROFILE_IDENTITY_MISMATCH')
        host = live['HostConfig']
        require(sorted(host.get('GroupAdd') or []) == sorted(groups), 'SUPPLEMENTARY_GROUPS_CHANGED')
        for key, expected in [('CapDrop', profile['cap_drop']), ('CapAdd', profile['cap_add']),
                              ('SecurityOpt', profile['security_opt'])]:
            require((host.get(key) or []) == expected, 'PROFILE_SECURITY_MISMATCH')
        require(host['ReadonlyRootfs'] == profile['read_only'] and host['NetworkMode'] == 'none', 'PROFILE_ISOLATION_MISMATCH')

    def inspect(self):
        result = subprocess.run(['docker', 'inspect', self.name], capture_output=True, text=True, check=True)
        live, = json.loads(result.stdout)
        require(live['Config']['Labels'].get('io.andy.gate-proof') == self.label, 'FIXTURE_IDENTITY_MISMATCH')
        return live

    def call(self, command, *, refused=False, **arguments):
        self.process.stdin.write(json.dumps({'command': command, 'arguments': arguments}) + '\n')
        self.process.stdin.flush()
        ready, _, _ = select.select([self.process.stdout], [], [], 20)
        require(ready, 'FIXTURE_RESPONSE_TIMEOUT')
        line = self.process.stdout.readline()
        require(line, 'FIXTURE_EXITED')
        result = json.loads(line)
        if refused:
            require(not result['ok'], 'INVALID_ACCESS_ACCEPTED')
            return result
        require(result['ok'], 'FIXTURE_REFUSED_' + result.get('reason', ''))
        return result.get('result')

    def close(self):
        if self.process.poll() is None:
            self.call('exit')
            self.process.stdin.close()
            self.process.wait(timeout=10)
        live = self.inspect()
        require(not live['State']['Running'], 'FIXTURE_NOT_STOPPED')
        subprocess.run(['docker', 'rm', live['Id']], capture_output=True, check=True)
        self.log.close()


def prove(inventory_path, source, output, image_map_path, candidate_image=None, api_only=False):
    require(socket.gethostname().split('.')[0] in {'ci01', 'ci02', 'ci03'}, 'CI_WORKER_REQUIRED')
    inventory_path, source, output = inventory_path.resolve(), source.resolve(), output.resolve()
    inventory = json.loads(inventory_path.read_text())
    image_map_path = image_map_path.resolve()
    image_map = json.loads(image_map_path.read_text())
    require(set(image_map) == {'version', 'images'} and image_map['version'] == 1, 'IMAGE_MAP_INVALID')
    require(inventory['version'] == 1 and len(inventory['profiles']) >= 2, 'PROFILES_REQUIRED')
    if candidate_image is not None:
        api = next(item for item in inventory['profiles'] if item['name'] == 'api')
        additional = [{**api, 'name': 'candidate-api', 'image': candidate_image, 'image_gate': True,
                       },
                      {**api, 'name': 'rollback-api'}]
        inventory['profiles'] = additional if api_only else inventory['profiles'] + additional
        if api_only:
            inventory['expected_roster'] = sorted(set(api['participants']))
    require(not api_only or candidate_image is not None, 'CANDIDATE_REQUIRED')
    require(not output.exists(), 'NEW_RECEIPT_REQUIRED')
    directory = output.parent
    fixture = directory / 'fixture'
    fixture.mkdir(mode=0o755)
    source.chmod(0o644)
    Path(__file__).chmod(0o644)
    run_id = uuid4().hex[:12]
    actors = []
    checks = []
    with Path('/srv/andy-ci/worker.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        operator_profile = {**inventory['profiles'][0], 'name': 'operator', 'user': '0',
                            'cap_drop': [], 'cap_add': [], 'security_opt': [], 'read_only': False}
        operator = Fixture(operator_profile, directory, inventory, run_id, source, image_map)
        actors.append(operator)
        try:
            roster = inventory['expected_roster']
            operator.call('initialize', participants=roster)
            initial = operator.call('metadata')
            for profile in inventory['profiles']:
                item = Fixture(profile, directory, inventory, run_id, source, image_map)
                actors.append(item)
                item.call('observe', participants=profile['participants'])
            writers = actors[1:]
            require(operator.call('status')['missing'] == [], 'PARTICIPANTS_MISSING')
            checks.append('ALL_PROFILE_PARTICIPANTS_REGISTERED')
            with ThreadPoolExecutor(max_workers=len(writers) + 1) as pool:
                reader = pool.submit(operator.call, 'read_atomic', seconds=1)
                list(pool.map(lambda item: item.call('cycles', participant=item.profile['participants'][0], count=12), writers))
                atomic_reads = reader.result()
            require(operator.call('status')['active'] == 0, 'CONCURRENT_RESERVATION_LOST')
            checks.append('CONCURRENT_ATOMIC_ADMISSION_AND_FINISH')
            state_owners = []
            for item in writers:
                require(item.call('admit', participant=item.profile['participants'][0], key='cycle'), 'ADMISSION_FAILED')
                state_owners.append(operator.call('metadata')['state.json']['uid'])
            require(operator.call('status')['active'] == len(writers), 'RESERVATION_COUNT_MISMATCH')
            window = operator.call('request_drain')['window']
            operator.call('wait_drained', window=window, timeout=0, refused=True)
            operator.call('claim_maintenance', window=window, refused=True)
            for item in writers:
                require(not item.call('admit', participant=item.profile['participants'][0], key='denied'), 'DRAIN_ADMITTED')
                item.call('finish', key='denied')
                item.call('finish', key='cycle')
            operator.call('wait_drained', window=window, timeout=0)
            hold = operator.call('claim_maintenance', window=window)
            status = operator.call('status')
            binding = {key: status[key] for key in ('gate_id', 'window', 'participants')}
            binding['hold'] = hold
            for item in writers:
                item.call('verify_hold_begin', binding=binding)
                operator.call('release_maintenance', window=window, hold=hold, refused=True)
                item.call('hold_end')
            operator.call('execute_begin', binding=binding)
            for item in writers:
                require(not item.call('admit', participant=item.profile['participants'][0], key='held'), 'HELD_ADMITTED')
                item.call('finish', key='held')
                item.call('verify_hold_begin', binding=binding, refused=True)
            operator.call('hold_end')
            operator.call('release_maintenance', window=window, hold=hold, refused=True)
            operator.call('release_maintenance', window=window, hold=hold, reconciled=True)
            operator.call('resume', window=window)
            for item in writers:
                item.call('cycles', participant=item.profile['participants'][0], count=2)
            checks += ['DRAIN_BLOCKS_NEW_ADMISSION', 'HOLD_ALL_PROFILES_EXECUTION_EXCLUSION',
                       'EXECUTION_RECEIPT_REQUIRES_RECONCILIATION', 'RELEASE_AND_RESUME_ALL_PROFILES']
            window = operator.call('request_drain')['window']
            hold = operator.call('claim_maintenance', window=window)
            status = operator.call('status')
            binding = {key: status[key] for key in ('gate_id', 'window', 'participants')}
            binding['hold'] = hold
            # Every filesystem object is checked, without weakening world access.
            for target, mode in [('', 0o2770), ('control.lock', 0o660), ('execution.lock', 0o660), ('state.json', 0o660)]:
                operator.call('damage', target=target, action='mode', value=mode | 0o004)
                if target == 'execution.lock':
                    failure = operator.call('verify_hold_begin', binding=binding, refused=True)
                    require('EXECUTION_LOCK_INVALID' in failure['reason'], 'WRONG_NEGATIVE_REASON')
                else:
                    operator.call('status', refused=True)
                operator.call('damage', target=target, action='mode', value=mode)
                operator.call('damage', target=target, action='gid', value=inventory['group_gid'] + 1)
                if target == 'execution.lock':
                    failure = operator.call('verify_hold_begin', binding=binding, refused=True)
                    require('EXECUTION_LOCK_INVALID' in failure['reason'], 'WRONG_NEGATIVE_REASON')
                else:
                    operator.call('status', refused=True)
                operator.call('damage', target=target, action='gid', value=inventory['group_gid'])
                original_uid = operator.call('metadata')[target or 'directory']['uid']
                operator.call('damage', target=target, action='uid', value=65534)
                if target == 'execution.lock':
                    failure = operator.call('verify_hold_begin', binding=binding, refused=True)
                    require('EXECUTION_LOCK_INVALID' in failure['reason'], 'WRONG_NEGATIVE_REASON')
                else:
                    operator.call('status', refused=True)
                operator.call('damage', target=target, action='uid', value=original_uid)
            for target in ('control.lock', 'execution.lock', 'state.json'):
                for damage in (('symlink', 'inode') if target.endswith('.lock') else ('symlink',)):
                    operator.call('damage', target=target, action=damage)
                    if target == 'execution.lock':
                        failure = operator.call('verify_hold_begin', binding=binding, refused=True)
                        require('EXECUTION_LOCK_' in failure['reason'], 'WRONG_NEGATIVE_REASON')
                    else:
                        operator.call('status', refused=True)
                    operator.call('damage', target=target, action='restore')
            checks.append('WRONG_MODE_GID_OWNER_SYMLINK_LOCK_INODE_REFUSED')
            negative = {**operator_profile, 'name': 'without-group', 'cap_drop': ['ALL'], 'expected_caps': None}
            outsider = Fixture(negative, directory, inventory, run_id, source, image_map, group=False)
            actors.append(outsider)
            outsider.call('status', refused=True)
            unknown = Fixture({**negative, 'name': 'unknown-owner', 'user': '65534:65534'}, directory, inventory, run_id, source, image_map)
            actors.append(unknown)
            unknown.call('status', refused=True)
            checks.append('MISSING_GROUP_AND_UNAUTHORIZED_UID_REFUSED')
            final = operator.call('metadata')
            require(all(final[name]['inode'] == initial[name]['inode'] for name in ('control.lock', 'execution.lock')), 'LOCK_INODE_CHANGED')
            require(set(state_owners) <= set(inventory['allowed_uids']), 'UNAUTHORIZED_STATE_OWNER')
            operator.call('release_maintenance', window=window, hold=hold)
            operator.call('resume', window=window)
            # Abrupt fixture exit leaves an active reservation. A restart never
            # treats process death as proof of an external effect's completion.
            thread_actor = writers[-1]
            thread_actor.call('abandon', participant=thread_actor.profile['participants'][0])
            require(thread_actor.process.wait(timeout=5) == 23, 'ABANDONED_FIXTURE_EXIT_CHANGED')
            thread_actor.close()
            actors.remove(thread_actor)
            thread_actor = Fixture(thread_actor.profile, directory, inventory, run_id, source, image_map)
            actors.append(thread_actor)
            unresolved = thread_actor.call('status')
            require(unresolved['active'] == 1 and unresolved['uncertain'] == 0, 'RESTART_REAPED_ACTIVE_CUSTODY')
            checks.append('ABANDONED_PROCESS_RESTART_PRESERVES_ACTIVE_CUSTODY')
            # A failed auxiliary thread adds an uncertain reservation; a second
            # restart must preserve both records and cannot claim maintenance.
            require(thread_actor.call('thread_error', participant=thread_actor.profile['participants'][0])['uncertain'] == 1, 'THREAD_UNCERTAINTY_LOST')
            window = operator.call('request_drain')['window']
            thread_actor.close()
            actors.remove(thread_actor)
            restarted = Fixture(thread_actor.profile, directory, inventory, run_id, source, image_map)
            actors.append(restarted)
            unresolved = restarted.call('status')
            require(unresolved['active'] == 2 and unresolved['uncertain'] == 1, 'RESTART_REAPED_CUSTODY')
            restarted.call('wait_drained', window=window, timeout=0, refused=True)
            restarted.call('claim_maintenance', window=window, refused=True)
            restarted.call('resume', window=window, refused=True)
            checks.append('THREAD_FAILURE_AND_RESTART_PRESERVE_UNCERTAIN_CUSTODY')
            result = {'status': 'PASS', 'worker': socket.gethostname(), 'inventory_sha256': digest(inventory_path),
                      'image_map_sha256': digest(image_map_path),
                      'effective_inventory_sha256': sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest(),
                      'gate_source_sha256': digest(source), 'harness_sha256': digest(__file__),
                      'profiles': inventory['profiles'], 'state_writer_uids': state_owners, 'checks': checks,
                      'image_provenance': {item.profile['image']: item.provenance for item in writers},
                      'unlocked_atomic_reads': atomic_reads,
                      'lock_inodes_preserved': True, 'network': 'none', 'productive_operations': False}
        finally:
            # Only the named, labelled disposable fixture owns this directory.
            for item in reversed(actors[1:]):
                item.close()
            operator.call('cleanup')
            operator.close()
            fixture.rmdir()
        result['fixture_cleanup'] = 'COMPLETE'
        output.write_text(json.dumps(result, sort_keys=True, indent=2) + '\n')
        output.chmod(0o600)
        print(json.dumps({'status': 'PASS', 'profiles': len(writers), 'checks': len(checks), 'receipt_sha256': digest(output)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--actor', action='store_true')
    parser.add_argument('--inventory', type=Path)
    parser.add_argument('--source', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--candidate-image')
    parser.add_argument('--image-map', type=Path)
    parser.add_argument('--api-only', action='store_true')
    args = parser.parse_args()
    if args.actor:
        actor()
    else:
        prove(args.inventory, args.source, args.output, args.image_map, args.candidate_image, args.api_only)
