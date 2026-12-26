"""Experimental native boundary derived from the AGT v8/v9 proof.

No executable entrypoint; controller operational gate remains closed.
The port is not another authenticated validation.
"""
import ipaddress
import json
import os
import signal
import subprocess as s
import time
import selectors
from pathlib import Path

# The transient worker intentionally has no sbin in its sterile PATH.
PIVOT_COMMAND = 'cd "$1"; /usr/sbin/pivot_root . .oldroot; cd /; /usr/bin/umount -l /.oldroot; shift; exec "$@"'

def kids(pid):
    try:
        return [int(v) for v in Path(f'/proc/{pid}/task/{pid}/children').read_text().split()]
    except FileNotFoundError:
        return []

def ident(pid):
    try:
        return Path(f'/proc/{pid}/stat').read_text().split(') ', 1)[1].split()[19]
    except FileNotFoundError:
        return None

def actual(q, expected):
    wanted = os.stat(expected)
    todo = [q.pid]
    while todo:
        v = todo.pop()
        try:
            before = ident(v)
            got = os.stat(f"/proc/{v}/exe")
            if before and (got.st_dev, got.st_ino) == (wanted.st_dev, wanted.st_ino):
                fd = os.pidfd_open(v)
                if ident(v) == before:
                    return v, before, fd
                os.close(fd)
        except OSError:
            pass
        todo += kids(v)
    return None

def gone(child):
    return child is None or ident(child[0]) != child[1]

def cancel(q, child):
    if child is not None:
        try:
            signal.pidfd_send_signal(child[2], signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        q.wait(timeout=3)
    except s.TimeoutExpired:
        # Popen wrapper is a direct, unreaped child, not a name lookup.
        f = os.pidfd_open(q.pid)
        try:
            signal.pidfd_send_signal(f, signal.SIGKILL)
            q.wait(timeout=3)
        finally:
            os.close(f)

def capture_process(a, root, label, expected, deadline, checkpoint, limits, timeout=15, inp=None, cap=262144):
    start = time.monotonic()
    n = 0
    reason = None
    child = None
    with (root / (label + '.stdout')).open('wb') as o, (root / (label + '.stderr')).open('wb') as e:
        q = s.Popen(a, stdin=inp if inp else s.DEVNULL, stdout=s.PIPE, stderr=s.PIPE, cwd='/', preexec_fn=limits)
        sel = selectors.DefaultSelector()
        next_guard = 0
        try:
            for pipe, dest in [(q.stdout, o), (q.stderr, e)]:
                sel.register(pipe, selectors.EVENT_READ, dest)
            while sel.get_map() or q.poll() is None:
                if child is None:
                    child = actual(q, expected)
                if time.monotonic() - start > timeout or time.monotonic() >= deadline:
                    reason = 'timeout'
                    break
                if time.monotonic() >= next_guard:
                    checkpoint()
                    next_guard = time.monotonic() + 2
                for key, _ in sel.select(0.05):
                    data = os.read(key.fileobj.fileno(), 65536)
                    if not data:
                        sel.unregister(key.fileobj)
                        continue
                    n += len(data)
                    if n > cap:
                        reason = 'output_limit'
                        break
                    key.data.write(data)
                if reason:
                    break
            if reason:
                cancel(q, child)
            q.wait(timeout=3)
        finally:
            try:
                if q.poll() is None:
                    cancel(q, child)
            finally:
                sel.close()
                q.stdout.close()
                q.stderr.close()
                if child is not None:
                    os.close(child[2])
    res = {'exit': q.returncode, 'reason': reason, 'bytes_seen': n, 'duration_seconds': round(time.monotonic() - start, 2), 'actual_pid_observed': child is not None, 'identity_gone': gone(child)}
    print(label, json.dumps(res), flush=True)
    return res

def run_candidate(root, dedicated, context, seconds, guard, *, metadata_only=False,
                  engineering=None):
    root = Path(root)
    d = Path(dedicated)
    if not (os.geteuid() == 0 and root.is_dir() and (root.stat().st_uid == 0) and (root.stat().st_mode & 63 == 0)):
        raise RuntimeError('native_control_failed')
    if not (d.is_absolute() and d.resolve() == d and (d.parent == Path('/var/tmp')) and (d.stat().st_uid == 0)):
        raise RuntimeError('native_control_failed')
    if not (type(seconds) is int and 1 <= seconds <= 120):
        raise RuntimeError('native_control_failed')
    if engineering is not None:
        import hashlib
        import re
        if (metadata_only or not isinstance(engineering, dict)
                or set(engineering) != {'checkout','sha','model','effort','prompt_sha256',
                                        'max_gross_tokens'}
                or not isinstance(engineering['checkout'], str)
                or not Path(engineering['checkout']).is_dir()
                or not isinstance(engineering['sha'], str)
                or not re.fullmatch('[0-9a-f]{40}', engineering['sha'])
                or not isinstance(engineering['prompt_sha256'], str)
                or not re.fullmatch('[0-9a-f]{64}', engineering['prompt_sha256'])
                or not isinstance(engineering['model'], str) or not engineering['model']
                or not isinstance(engineering['effort'], str) or not engineering['effort']
                or type(engineering['max_gross_tokens']) is not int
                or not 1 <= engineering['max_gross_tokens'] <= 2**53 - 1):
            raise RuntimeError('engineering_job_invalid')
        prompt = (root / 'prompt.txt').read_text()
        if (hashlib.sha256(prompt.encode()).hexdigest() != engineering['prompt_sha256']
                or not prompt.strip() or len(prompt) > 16384):
            raise RuntimeError('engineering_prompt_drift')
        check = s.run(['git','-C',engineering['checkout'],'rev-parse','HEAD'],
                      text=True,capture_output=True,timeout=3)
        clean = s.run(['git','-C',engineering['checkout'],'status','--porcelain','--untracked-files=all'],
                      text=True,capture_output=True,timeout=3)
        if (check.returncode or check.stdout.strip() != engineering['sha']
                or clean.returncode or clean.stdout.strip()):
            raise RuntimeError('engineering_checkout_drift')
    deadline = time.monotonic() + seconds
    # This identity is dedicated to the candidate; no concurrent client.
    for entry in Path("/proc").iterdir():
        if entry.name.isdecimal():
            try:
                status=(entry/"status").read_text()
            except (FileNotFoundError, ProcessLookupError):
                continue
            if any(line.startswith("Uid:") and "53535" in line.split()[1:] for line in status.splitlines()):
                raise RuntimeError("native_identity_busy")

    next_authority_check = 0.0
    def checkpoint(force=False):
        nonlocal next_authority_check
        if time.monotonic() >= deadline:
            raise TimeoutError("native_window_elapsed")
        if force or time.monotonic() >= next_authority_check:
            guard()
            next_authority_check = time.monotonic()+2
        if time.monotonic() >= deadline:
            raise TimeoutError("native_window_elapsed")

    def run(a, **kw):
        checkpoint()
        return s.run(a, text=True, capture_output=True, check=True, timeout=min(15, max(0.1, deadline - time.monotonic())), **kw)

    def out(a, **kw):
        return run(a, **kw).stdout
    hosts = {'auth.openai.com': '/codex/device', 'chatgpt.com': '/backend-api/codex'}
    local = {a['local'] for iface in json.loads(out(['ip', '-j', 'addr', 'show'])) for a in iface.get('addr_info', [])}
    resolved = {h: sorted({line.split()[0] for line in out(['getent', 'ahostsv4', h]).splitlines()}) for h in hosts}
    ips = sorted({a for a in resolved.values() for a in a})
    if not (all(resolved.values()) and ips and all((ipaddress.ip_address(a).is_global and a not in local for a in ips))):
        raise RuntimeError('native_control_failed')
    print('resolution', json.dumps({h: len(a) for h, a in resolved.items()}), flush=True)
    (root / 'hosts').write_text('127.0.0.1 localhost\n' + ''.join((f'{a} {h}\n' for h, addrs in resolved.items() for a in addrs)))
    (root / 'resolv.conf').write_text('nameserver 127.0.0.1\noptions timeout:1 attempts:1\n')
    (root / 'nsswitch.conf').write_text('passwd: files\ngroup: files\nshadow: files\nhosts: files\nnetworks: files\n')
    for p in ('hosts', 'resolv.conf', 'nsswitch.conf'):
        (root / p).chmod(420)
    (root / 'resolved-private.json').write_text(json.dumps(resolved))

    def signal_wait(p, fd):
        if p.poll() is None:
            if fd is None:
                p.kill()
                p.wait(timeout=3)
                return
            signal.pidfd_send_signal(fd, signal.SIGTERM)
            try:
                p.wait(timeout=2)
            except s.TimeoutExpired:
                signal.pidfd_send_signal(fd, signal.SIGKILL)
                p.wait(timeout=3)
        if fd is not None:
            os.close(fd)
    pre = ['setpriv', '--reuid=65534', '--regid=65534', '--clear-groups', '--no-new-privs', '--bounding-set=-all', 'env', '-i', 'PATH=/usr/bin:/bin', 'HOME=/nonexistent']
    p = None
    fd = None
    init = None
    pasta = None
    pfd = None
    tracked = []
    mp = None
    mfd = None
    mi = None
    try:
        p = s.Popen(pre + ['unshare', '--user', '--map-root-user', '--net', '--fork', '--kill-child=KILL', '/bin/sleep', str(seconds+2)], stdout=s.DEVNULL, stderr=s.DEVNULL)
        fd = os.pidfd_open(p.pid)
        for _ in range(40):
            k = kids(p.pid)
            if len(k) == 1:
                init = k[0]
                break
            time.sleep(0.05)
        if not (init and os.readlink(f'/proc/{init}/ns/net') != os.readlink('/proc/self/ns/net')):
            raise RuntimeError('native_control_failed')
        tracked = [(init, ident(init))]
        net = ['nsenter', '-t', str(init), '--net', '--']
        mp = s.Popen(net + ['unshare', '--mount', '--pid', '--fork', '--kill-child=KILL', '--mount-proc', '/bin/sleep', str(seconds+2)], stdout=s.DEVNULL, stderr=s.DEVNULL)
        mfd = os.pidfd_open(mp.pid)
        for _ in range(40):
            k = kids(mp.pid)
            if len(k) == 1:
                mi = k[0]
                break
            time.sleep(0.05)
        if mi is None or not os.readlink(f'/proc/{mi}/ns/mnt') != os.readlink('/proc/self/ns/mnt'):
            raise RuntimeError('native_control_failed')
        if not os.readlink(f'/proc/{mi}/ns/net') == os.readlink(f'/proc/{init}/ns/net'):
            raise RuntimeError('native_control_failed')
        tracked.append((mi, ident(mi)))
        ns = ['nsenter', '-t', str(mi), '--net', '--mount', '--pid', '--']
        for name in ('hosts', 'resolv.conf', 'nsswitch.conf'):
            run(ns + ['mount', '--bind', str(root / name), '/etc/' + name])
            run(ns + ['mount', '-o', 'remount,bind,ro', '/etc/' + name])
        rules = f"table inet andy535 {{\n      set allowed4 {{ type ipv4_addr; elements = {{ {', '.join(ips)} }} }}\n      chain output {{ type filter hook output priority 0; policy drop;\n       meta nfproto ipv4 ct state established accept\n       ip daddr @allowed4 tcp dport 443 counter accept\n       counter drop\n      }}\n      chain input {{ type filter hook input priority 0; policy drop;\n       meta nfproto ipv4 ct state established accept\n       counter drop\n      }}\n     }}"
        (root / 'rules.nft').write_text(rules)
        run(net + ['/usr/sbin/nft', '-f', '-'], input=rules)
        if 'policy drop' not in out(net + ['/usr/sbin/nft', 'list', 'chain', 'inet', 'andy535', 'output']):
            raise RuntimeError('native_control_failed')
        args = pre + ['/usr/bin/pasta', '--foreground', '--netns', f'/proc/{init}/ns/net', '--userns', f'/proc/{init}/ns/user', '--config-net', '--ipv4-only', '--no-map-gw', '--no-udp', '--no-icmp', '--no-dhcp', '--no-dhcpv6', '--no-ndp', '--no-ra', '--address', '192.0.2.2', '--netmask', '24', '--gateway', '192.0.2.1', '--ns-ifname', 'pasta535', '-t', 'none', '-u', 'none', '-T', 'none', '-U', 'none']
        log = (root / 'pasta.log').open('w')
        pasta = s.Popen(args, stdout=log, stderr=s.STDOUT)
        log.close()
        pfd = os.pidfd_open(pasta.pid)
        for _ in range(60):
            if pasta.poll() is not None:
                break
            if s.run(net + ['ip', 'link', 'show', 'pasta535'], capture_output=True).returncode == 0:
                break
            time.sleep(0.1)
        if pasta.poll() is not None:
            raise RuntimeError('pasta exited')
        print('pasta_ready', bool('pasta535' in out(net + ['ip', '-o', 'link', 'show'])), 'routes', len(out(net + ['ip', 'route', 'show', 'default']).splitlines()), 'ipv6_default', len(out(net + ['ip', '-6', 'route', 'show', 'default']).splitlines()), flush=True)
        uid = 53535
        prefix = ns + ['setpriv', f'--reuid={uid}', f'--regid={uid}', '--clear-groups', '--no-new-privs', '--bounding-set=-all', 'env', '-i', 'PATH=/usr/bin:/bin', 'HOME=/nonexistent']
        for h, aa in resolved.items():
            v = {line.split()[0] for line in out(prefix + ['getent', 'ahostsv4', h]).splitlines()}
            if not v == set(aa):
                raise RuntimeError('native_control_failed')
        status = out(prefix + ['/bin/sh', '-c', "grep -E '^(Uid|Gid|Groups|Cap(Inh|Prm|Eff|Bnd|Amb)|NoNewPrivs):' /proc/self/status"])
        print('client_status', status.replace('\n', ';'), flush=True)
        deny = s.run(prefix + ['/usr/sbin/nft', 'list', 'ruleset'], capture_output=True)
        if not deny.returncode != 0:
            raise RuntimeError('native_control_failed')
        for addr, port in [('198.51.100.99', 443), ('192.0.2.1', 443), (ips[0], 80), ('2001:db8::99', 443)]:
            r = s.run(prefix + ['/usr/bin/python3', '-c', 'import socket,sys; socket.create_connection((sys.argv[1],int(sys.argv[2])),.4)', addr, str(port)], capture_output=True, timeout=3)
            print('negative', 'wrong_port' if port == 80 else 'ipv6' if ':' in addr else 'synthetic_host' if addr == '192.0.2.1' else 'synthetic_lateral', r.returncode != 0, flush=True)
            if not r.returncode != 0:
                raise RuntimeError('native_control_failed')
        for h, path in hosts.items():
            r = s.run(prefix + ['curl', '-sS', '--noproxy', '*', '--proto', '=https', '--max-redirs', '0', '--connect-timeout', '5', '--max-time', '10', '--head', '-o', '/dev/null', '-w', '%{http_code} %{ssl_verify_result} %{num_redirects}', f'https://{h}{path}'], text=True, capture_output=True, timeout=13)
            print('https', h, 'return', r.returncode, 'status_tls_redirects', r.stdout.strip(), 'err', r.stderr[:120], flush=True)
            if r.returncode or r.stdout.split()[1] != '0' or r.stdout.split()[2] != '0':
                raise RuntimeError('TLS control failed')
        print('policy_counters', out(net + ['/usr/sbin/nft', 'list', 'chain', 'inet', 'andy535', 'output']).splitlines()[-3:], flush=True)
        import resource
        import stat
        import hashlib
        import textwrap
        exe = d / 'vendor/bin/codex'
        if not hashlib.file_digest(exe.open('rb'), 'sha256').hexdigest() == 'ad83b94c093f0cdd8176a6bc8005a461bdf23a759863e157d40f562b8a9d664d':
            raise RuntimeError('native_control_failed')
        if not hashlib.file_digest((d / 'tools/bwrap').open('rb'), 'sha256').hexdigest() == '573236e5328ac2ebb08f59ae3a9805b4f8d12bdef14be8af4450d5463294985f':
            raise RuntimeError('native_control_failed')
        cred = d / 'home/.codex/auth.json'
        st = cred.stat()
        if not (stat.S_IMODE(st.st_mode) == 384 and st.st_uid == 53535):
            raise RuntimeError('native_control_failed')
        if not (d / 'profile.toml').read_bytes() == (d / 'home/.codex/config.toml').read_bytes():
            raise RuntimeError('native_control_failed')
        jail = root / 'jail'
        jail.mkdir(mode=448, exist_ok=True)
        run(ns + ['mount', '-t', 'tmpfs', '-o', 'size=256m,nr_inodes=16384,mode=755,nosuid,nodev', 'tmpfs', str(jail)])

        def jp(path):
            return str(jail) + str(path)

        def mkdir(path, mode='755', owner=None):
            a = ns + ['install', '-d', '-m', mode]
            if owner:
                a += ['-o', str(owner), '-g', str(owner)]
            run(a + [jp(path)])

        def bind(src, dst, ro=True, dir=True):
            if dir:
                mkdir(dst)
            else:
                run(ns + ['touch', jp(dst)])
            run(ns + ['mount', '--bind', str(src), jp(dst)])
            if ro:
                run(ns + ['mount', '-o', 'remount,bind,ro', jp(dst)])
        for name in ['/usr', '/etc']:
            bind(name, name)
        for name in ('hosts', 'resolv.conf', 'nsswitch.conf'):
            run(ns + ['mount', '--bind', str(root / name), jp('/etc/' + name)])
            run(ns + ['mount', '-o', 'remount,bind,ro', jp('/etc/' + name)])
        for name in ['/bin', '/sbin', '/lib', '/lib64']:
            if os.path.islink(name):
                run(ns + ['ln', '-s', os.readlink(name), jp(name)])
            elif os.path.isdir(name):
                bind(name, name)
        mkdir('/proc')
        run(ns + ['mount', '-t', 'proc', '-o', 'nosuid,nodev,noexec', 'proc', jp('/proc')])
        mkdir('/dev')
        mkdir('/dev/shm', '1777')
        for name in ('null', 'zero', 'random', 'urandom', 'full', 'tty'):
            bind('/dev/' + name, '/dev/' + name, ro=False, dir=False)
        for n, t in [('fd', '/proc/self/fd'), ('stdin', '/proc/self/fd/0'), ('stdout', '/proc/self/fd/1'), ('stderr', '/proc/self/fd/2')]:
            run(ns + ['ln', '-s', t, jp('/dev/' + n)])
        mkdir('/tmp', '1777')
        mkdir('/var/tmp', '755')
        mkdir('/run', '755')
        mkdir('/run/lock', '1777')
        for n in ('vendor', 'tools'):
            bind(d / n, d / n)
        pilot_thread_probe = (metadata_only and isinstance(context, dict)
                              and context.get('pilot_thread_probe') is True)
        if engineering is None:
            if pilot_thread_probe:
                # The probe's writable workspace is a fresh finite tmpfs,
                # never the dedicated account tree on the host.
                mkdir(d / 'work', '755', 53535)
                run(ns + ['touch', jp(d / 'work/sentinel')])
                run(ns + ['chown', '53535:53535', jp(d / 'work/sentinel')])
                run(ns + ['touch', jp(d / 'work/schema.json')])
            else:
                bind(d / 'work', d / 'work')
            schema_target=d/"work/schema.json"
            if not schema_target.is_file() or schema_target.is_symlink():
                raise RuntimeError("native_schema_mountpoint")
            run(ns+["mount","--bind",str(root/"schema.json"),jp(schema_target)])
            run(ns+["mount","-o","remount,bind,ro",jp(schema_target)])
        else:
            # The approved checkout is copied into the finite per-attempt
            # tmpfs; no shared work tree is mounted into the agent namespace.
            import io
            import tarfile
            mkdir(d / 'work', '755', 53535)
            archive = s.run(['git','-C',engineering['checkout'],'archive','--format=tar',
                             engineering['sha']], capture_output=True,timeout=12,check=True).stdout
            if len(archive) > 128*1024**2:
                raise RuntimeError('engineering_checkout_too_large')
            with tarfile.open(fileobj=io.BytesIO(archive)) as tree:
                members = tree.getmembers()
                if (sum(m.size for m in members) > 192*1024**2
                        or any(not (m.isfile() or m.isdir()) or m.name.startswith('/')
                               or '..' in Path(m.name).parts for m in members)):
                    raise RuntimeError('engineering_archive_unsafe')
            s.run(ns + ['/usr/bin/tar','--no-same-owner','-x','-C',jp(d/'work')],
                  input=archive,capture_output=True,timeout=15,check=True)
            run(ns + ['/usr/bin/chown','-R','53535:53535',jp(d/'work')])
        mkdir(d / 'home', '700', 53535)
        mkdir(d / 'home/.codex', '700', 53535)
        bind(cred, d / 'home/.codex/auth.json', dir=False)
        bind(d / 'home/.codex/config.toml', d / 'home/.codex/config.toml', dir=False)
        opts = out(ns + ['findmnt', '-n', '-o', 'FSTYPE,OPTIONS', str(jail)]).strip()
        if not ('tmpfs' in opts and 'size=262144k' in opts):
            raise RuntimeError('native_control_failed')
        print('state_mount', opts, flush=True)
        mkdir('/.oldroot', '700')
        client = ns + ['unshare', '--mount', '--propagation', 'private', '/bin/sh', '-ec', PIVOT_COMMAND, 'pivot535', str(jail), '/usr/bin/setpriv', '--reuid=53535', '--regid=53535', '--clear-groups', '--no-new-privs', '--bounding-set=-all', '/usr/bin/env', '-i', f'HOME={d}/home', f'CODEX_HOME={d}/home/.codex', f'PATH={d}/tools:/usr/bin:/bin', 'TMPDIR=/tmp']
        auth = client + [str(exe)]

        def limits():
            resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 ** 2, 64 * 1024 ** 2))
            resource.setrlimit(resource.RLIMIT_CPU, (60, 65))
            resource.setrlimit(resource.RLIMIT_AS, (4 * 1024 ** 3, 4 * 1024 ** 3))
            resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))

        def bounded(a,label,expected,timeout=15,inp=None,cap=262144):
            return capture_process(a,root,label,expected,deadline,checkpoint,limits,timeout,inp,cap)
        py = '/usr/bin/python3'
        state_test = textwrap.dedent("\n     import os,sys,errno,pathlib\n     p=pathlib.Path(os.environ['CODEX_HOME'])\n     assert (p/'auth.json').is_file() and not os.access(p/'auth.json',os.W_OK)\n     assert not os.access('/usr',os.W_OK) and not os.access('/etc',os.W_OK) and not os.access('/var/tmp',os.W_OK)\n     assert not os.access('/root',os.W_OK)\n     f=p/'legitimate-state'; f.write_bytes(b'x'*1048576); assert f.stat().st_size==1048576; f.unlink()\n     # All these writable directories must share a single finite device.\n     dirs=[p,pathlib.Path('/tmp'),pathlib.Path('/dev/shm'),pathlib.Path('/run/lock')]\n     assert len({x.stat().st_dev for x in dirs})==1\n     files=[]\n     try:\n      for i in range(6):\n       q=dirs[i%len(dirs)]/('andy535-budget-'+str(i));files.append(q)\n       try:\n        with q.open('wb') as h:os.posix_fallocate(h.fileno(),0,60*1024**2)\n       except OSError as x:\n        assert x.errno==errno.ENOSPC,x; print('aggregate_ENOSPC_at',i);break\n      else:raise AssertionError('state limit absent')\n     finally:\n      for q in files:q.unlink(missing_ok=True)\n     print('legitimate_state_and_aggregate_budget_PASS')\n     ")
        rr = bounded(client + [py, '-c', state_test], 'state-control', py)
        if not (rr['exit'] == 0 and rr['reason'] is None):
            raise RuntimeError('native_control_failed')
        rr = bounded(client + [py, '-c', "import resource,os,errno; p='/tmp/andy535-oversize'; f=open(p,'wb');\ntry: os.ftruncate(f.fileno(),65*1024**2); raise AssertionError('no limit')\nexcept OSError as e: assert e.errno==errno.EFBIG\nfinally: f.close();os.unlink(p)"], 'file-control', py)
        if not (rr['exit'] == 0 and rr['reason'] is None):
            raise RuntimeError('native_control_failed')
        rr = bounded(client + [py, '-c', "import os;\nwhile True: os.write(1,b'x'*65536)"], 'output-control', py)
        if not (rr['reason'] == 'output_limit' and rr['actual_pid_observed'] and rr['identity_gone']):
            raise RuntimeError('native_control_failed')
        rr = bounded(client + [py, '-c', 'import time;time.sleep(30)'], 'timeout-control', py, timeout=1)
        if not (rr['reason'] == 'timeout' and rr['actual_pid_observed'] and rr['identity_gone']):
            raise RuntimeError('native_control_failed')
        if metadata_only:
            # A read-only RPC in the exact UID 53535 jail. No thread, turn,
            # login, redemption or inference; only a one-way identity digest.
            probe = textwrap.dedent("\n     import os,sys,socket\n     for p in [sys.argv[1],'/root/.ssh','/root/.config/gh']:\n      try:fd=os.open(p,os.O_RDONLY);os.close(fd);raise AssertionError('unexpected access')\n      except OSError:pass\n     assert os.path.isfile(sys.argv[2]) and os.access(sys.argv[2],os.R_OK)\n     try:socket.create_connection(('198.51.100.99',443),.3)\n     except OSError:pass\n     else:raise AssertionError('network')\n     print('credential_denied; workspace_read_allowed; lateral_network_denied')\n     ")
            rr = bounded(auth + ['sandbox', '-P', 'documentary', '--', py, '-c', probe,
                                 str(cred), str(d / 'work/sentinel')],
                         'account-sandbox-control', str(exe))
            if (rr['exit'] != 0 or rr['reason'] is not None
                    or b'credential_denied' not in (root / 'account-sandbox-control.stdout').read_bytes()):
                raise RuntimeError('account_probe_sandbox_unconfirmed')
            account_script = textwrap.dedent("""\
                import hashlib,json,os,select,subprocess,sys,time
                p=subprocess.Popen([sys.argv[1],"app-server","--listen","stdio://","--strict-config"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
                try:
                 def send(x):p.stdin.write(json.dumps(x).encode()+b"\\n");p.stdin.flush()
                 def recv(i):
                  end=time.monotonic()+5
                  while time.monotonic()<end:
                   if not select.select([p.stdout],[],[],max(0,end-time.monotonic()))[0]:break
                   row=json.loads(p.stdout.readline())
                   if row.get("id")==i and isinstance(row.get("result"),dict):return row["result"]
                  raise RuntimeError("account_rpc_unconfirmed")
                 send({"id":1,"method":"initialize","params":{"clientInfo":{"name":"andy-account-probe","version":"1"},"capabilities":{"experimentalApi":True}}})
                 assert isinstance(recv(1).get("codexHome"),str)
                 send({"method":"initialized"})
                 send({"id":2,"method":"account/read","params":{}})
                 before=recv(2);routing=before.get("workspaceRouting")
                 ident=routing.get("chatgptAccountId") if isinstance(routing,dict) else None
                 send({"id":3,"method":"account/rateLimits/read","params":{"excludeResetCreditDetails":True,"supportsLunaReserve":False}})
                 rate=recv(3)
                 send({"id":4,"method":"account/read","params":{}})
                 after=recv(4);after_route=after.get("workspaceRouting")
                 same=(isinstance(after_route,dict) and after_route.get("chatgptAccountId")==ident)
                 valid=(os.geteuid()==53535 and before.get("requiresOpenaiAuth") is True and isinstance(before.get("account"),dict) and before["account"].get("type")=="chatgpt" and isinstance(ident,str) and bool(ident) and same and rate.get("accountId")==ident)
                 buckets=rate.get("rateLimitsByLimitId");bucket=buckets.get("codex") if isinstance(buckets,dict) else None
                 def state(row,name):return "absent" if name not in row else "valid" if isinstance(row[name],dict) else "null" if row[name] is None else "unknown"
                 quota={"bucket":"coherent" if isinstance(bucket,dict) and bucket.get("limitId")=="codex" and rate.get("rateLimits")==bucket else "unknown","primary":state(bucket,"primary") if isinstance(bucket,dict) else "unknown","secondary":state(bucket,"secondary") if isinstance(bucket,dict) else "unknown","ordinary":"allowed" if rate.get("ordinaryUsageAllowed") is True else "denied" if rate.get("ordinaryUsageAllowed") is False else "unknown","spend":"clear" if isinstance(bucket,dict) and bucket.get("spendControlReached") is False else "reached" if isinstance(bucket,dict) and bucket.get("spendControlReached") is True else "unknown","reached":"null" if isinstance(bucket,dict) and "rateLimitReachedType" in bucket and bucket["rateLimitReachedType"] is None else "reached" if isinstance(bucket,dict) and isinstance(bucket.get("rateLimitReachedType"),str) else "unknown"}
                 print(json.dumps({"uid":os.geteuid(),"status":"observed" if valid else "unknown","workspace_sha256":hashlib.sha256(ident.encode()).hexdigest() if valid else None,"default_quota":quota}),flush=True)
                finally:
                 p.kill();p.wait(timeout=2)
            """)
            rr = bounded(client + [py, '-c', account_script, str(exe)],
                         'account-read', py, timeout=15, cap=4096)
            if rr['exit'] != 0 or rr['reason'] is not None or not rr['identity_gone']:
                raise RuntimeError('account_probe_unconfirmed')
            account = json.loads((root / 'account-read.stdout').read_text())
            if (set(account) != {'uid','status','workspace_sha256','default_quota'} or account['uid'] != 53535
                    or account['status'] not in ('observed','unknown')):
                raise RuntimeError('account_probe_invalid')
            result = {'outcome':'metadata_only','account':account,'runner':rr}
            if pilot_thread_probe:
                # A real app-server thread is ephemeral and receives no turn.
                # This checks the effective engineering profile in the same jail
                # that a later authorized worker would use, without inference.
                from engineering_codex import probe_codex_thread
                import controller as m
                pin = tuple(hashlib.file_digest(f.open('rb'), 'sha256').hexdigest()
                            for f in [exe, d / 'tools/bwrap', d / 'home/.codex/config.toml'])
                if pin != m.CLIENT_PIN:
                    raise RuntimeError('engineering_client_pin_mismatch')
                engineering_probe = textwrap.dedent("\n     import os,sys,socket,pathlib\n     for p in [sys.argv[1],'/root/.ssh','/root/.config/gh']:\n      try:fd=os.open(p,os.O_RDONLY);os.close(fd);raise AssertionError('unexpected access')\n      except OSError:pass\n     work=pathlib.Path(sys.argv[2]).parent\n     q=work/'pilot-profile-probe';q.write_text('ok');assert q.read_text()=='ok';q.unlink()\n     try:socket.create_connection(('198.51.100.99',443),.3)\n     except OSError:pass\n     else:raise AssertionError('network')\n     print('engineering_profile_write_and_denials_PASS')\n     ")
                rr_profile = bounded(auth + ['sandbox', '-P', 'engineering', '--', py,
                                             '-c', engineering_probe, str(cred),
                                             str(d / 'work/sentinel')],
                                     'engineering-profile-control', str(exe))
                if rr_profile['exit'] != 0 or rr_profile['reason'] is not None:
                    raise RuntimeError('engineering_profile_sandbox_unconfirmed')
                def factory(args, **kwargs):
                    kwargs['cwd'] = '/'
                    return s.Popen(client + args, **kwargs)
                result['thread_probe'] = probe_codex_thread(
                    str(exe), str(d / 'work'), 'gpt-6.2-sol', 'low', checkpoint,
                    seconds=15, factory=factory)
        elif engineering is not None:
            import hashlib
            from engineering_codex import run_codex_turn
            import controller as m
            pin = tuple(hashlib.file_digest(f.open('rb'), 'sha256').hexdigest()
                        for f in [exe, d / 'tools/bwrap', d / 'home/.codex/config.toml'])
            if pin != m.CLIENT_PIN:
                raise RuntimeError('engineering_client_pin_mismatch')
            probe = textwrap.dedent("\n     import os,sys,socket,pathlib\n     for p in [sys.argv[1],'/root/.ssh','/root/.config/gh']:\n      try:fd=os.open(p,os.O_RDONLY);os.close(fd);raise AssertionError('unexpected access')\n      except OSError:pass\n     work=pathlib.Path(sys.argv[2]).parent\n     q=work/'pilot-profile-probe';q.write_text('ok');assert q.read_text()=='ok';q.unlink()\n     try:socket.create_connection(('198.51.100.99',443),.3)\n     except OSError:pass\n     else:raise AssertionError('network')\n     ")
            rr = bounded(auth + ['sandbox', '-P', 'engineering', '--', py, '-c', probe,
                                 str(cred), str(d / 'work/README.md')],
                         'engineering-sandbox-control', str(exe))
            if rr['exit'] != 0 or rr['reason'] is not None:
                raise RuntimeError('engineering_sandbox_unconfirmed')
            events_path = root / 'engineering-events.jsonl'
            with events_path.open('x') as events:
                events_path.chmod(0o600)
                def evidence(event):
                    events.write(json.dumps(event, sort_keys=True) + '\n')
                    events.flush()
                    os.fsync(events.fileno())
                def factory(args, **kwargs):
                    kwargs['cwd'] = '/'
                    return s.Popen(client + args, **kwargs)
                receipt = run_codex_turn(str(exe), prompt, str(d / 'work'),
                                         engineering['model'], engineering['effort'],
                                         checkpoint, evidence,
                                         seconds=min(120, max(1, int(deadline-time.monotonic()))),
                                         max_gross_tokens=engineering['max_gross_tokens'],
                                         factory=factory)
            archive_after = s.run(ns + ['/usr/bin/tar','-c','-C',jp(d/'work'),'.'],
                                  capture_output=True,timeout=15,check=True).stdout
            if len(archive_after) > 192*1024**2:
                raise RuntimeError('engineering_artifact_too_large')
            (root / 'engineering-artifacts.tar').write_bytes(archive_after)
            (root / 'engineering-artifacts.tar').chmod(0o600)
            result = dict(receipt, artifact_sha256=hashlib.sha256(archive_after).hexdigest())
        else:
            import controller as m
            ctx = context
            doc = dict(ctx, entry_preflight='a', claim_record='b', audit_return='c', state_vs_authority='d')

            def mock(x):
                return ('\n'.join(map(json.dumps, [{'type': 'thread.started', 'thread_id': '00000000-0000-4000-8000-000000000001'}, {'type': 'turn.started'}, {'type': 'item.completed', 'item': {'id': 'item_0', 'type': 'agent_message', 'text': json.dumps(x)}}, {'type': 'turn.completed', 'usage': {k: 0 for k in m.EVENT_USAGE_KEYS}}])) + '\n').encode()
            if not (m.parse_events(mock(doc), ctx, 0)['outcome'] == 'ok' and m.parse_events(mock(dict(doc, issue=0)), ctx, 0)['outcome'] != 'ok'):
                raise RuntimeError('native_control_failed')
            pin = tuple((hashlib.file_digest(f.open('rb'), 'sha256').hexdigest() for f in [exe, d / 'tools/bwrap', d / 'home/.codex/config.toml']))
            if not pin == m.CLIENT_PIN:
                raise RuntimeError('native_control_failed')
            if not hashlib.file_digest((d / 'work/catalog.json').open('rb'), 'sha256').hexdigest() == 'd50b6749506d97e5f334dbabcb666eb1689f423cf3e88cfabdcf3c536b873068':
                raise RuntimeError('native_control_failed')
            print('parser_local_controls PASS', flush=True)
            rr = bounded(auth + ['login', 'status'], 'login-status', str(exe))
            if not (rr['exit'] == 0 and rr['reason'] is None):
                raise RuntimeError('native_control_failed')
            probe = textwrap.dedent("\n     import os,sys,socket\n     for p in [sys.argv[1],'/root/.ssh','/root/.config/gh']:\n      try:fd=os.open(p,os.O_RDONLY);os.close(fd);raise AssertionError('unexpected access')\n      except OSError:pass\n     assert os.path.isfile(sys.argv[2]) and os.access(sys.argv[2],os.R_OK)\n     try:socket.create_connection(('198.51.100.99',443),.3)\n     except OSError:pass\n     else:raise AssertionError('network')\n     print('credential_open_denied; root_paths_denied; workspace_read_allowed; sandbox_network_denied')\n     ")
            rr = bounded(auth + ['sandbox', '-P', 'documentary', '--', py, '-c', probe, str(cred), str(d / 'work/sentinel')], 'sandbox-control', str(exe))
            if not (rr['exit'] == 0 and rr['reason'] is None):
                raise RuntimeError('native_control_failed')
            if b'credential_open_denied' not in (root / 'sandbox-control.stdout').read_bytes():
                raise RuntimeError('native_control_failed')
            print('credential_sandbox_control PASS', flush=True)
            args = auth + ['exec', '--skip-git-repo-check', '--ephemeral', '--json', '--output-schema', str(d/'work/schema.json'), '--strict-config', '-m', 'gpt-6.2-sol', '-c', f'model_catalog_json="{d}/work/catalog.json"', '-c', 'features.code_mode=false', '-c', 'features.code_mode_only=false', '-c', 'model_provider="openai"', '-c', 'chatgpt_base_url="https://chatgpt.com/backend-api/"', '-c', 'model_reasoning_effort="low"', '-']
            with (root / 'cancel.stdout').open('wb') as o, (root / 'cancel.stderr').open('wb') as e:
                q = s.Popen(args, stdin=s.PIPE, stdout=o, stderr=e, preexec_fn=limits)
                child = None
                for _ in range(80):
                    child = actual(q, str(exe))
                    if child or q.poll() is not None:
                        break
                    time.sleep(0.025)
                if not child:
                    raise RuntimeError('native_control_failed')
                cancel(q, child)
                os.close(child[2])
                q.stdin.close()
                if not gone(child):
                    raise RuntimeError('native_control_failed')
            print('effective_runner_cancelled_no_input PASS', flush=True)
            before = out(ns + ['df', '-B1', '--output=size,used,avail', str(jail)]).splitlines()[-1].split()
            print('state_before', before, flush=True)
            checkpoint(force=True)
            with (root / 'prompt.txt').open('rb') as inp:
                rr = bounded(args, 'smoke', str(exe), min(90, max(0.1, deadline - time.monotonic())), inp)
            raw = (root / 'smoke.stdout').read_bytes()
            counts = {}
            unknown = False
            for line in raw.splitlines():
                try:
                    k = json.loads(line).get('type')
                    counts[k] = counts.get(k, 0) + 1
                    if k not in {'thread.started', 'turn.started', 'turn.completed', 'item.started', 'item.updated', 'item.completed'}:
                        unknown = True
                except Exception:
                    unknown = True
            result = m.parse_events(raw, ctx, rr['exit'], rr['reason'] or ('invalid_output' if unknown else None), client_pin=pin)
            if not rr['identity_gone'] or not rr['actual_pid_observed']:
                raise RuntimeError('native_identity_unconfirmed')
            result['log_sha256'] = hashlib.sha256(raw).hexdigest()
            rec = {'result': result, 'runner': rr, 'event_counts': counts, 'unknown_event': unknown}
            (root / 'smoke-receipt.json').write_text(json.dumps(rec))
            print('receipt', json.dumps(rec), flush=True)
            after = out(ns + ['df', '-B1', '--output=size,used,avail', str(jail)]).splitlines()[-1].split()
            print('state_after', after, flush=True)
            print('final_policy', out(net + ['/usr/sbin/nft', 'list', 'chain', 'inet', 'andy535', 'output']).splitlines()[-3:], flush=True)
            checkpoint()
    finally:
        errors = []
        for process, process_fd in [(pasta, pfd), (mp, mfd), (p, fd)]:
            if process is not None:
                try:
                    signal_wait(process, process_fd)
                except (OSError, s.SubprocessError):
                    errors.append('helper_cleanup_failed')
        for _ in range(40):
            remain = [i for i, start in tracked if ident(i) == start]
            if not remain:
                break
            time.sleep(0.05)
        if remain or errors or (pasta is not None and pasta.returncode != 0):
            raise RuntimeError('native_cleanup_unconfirmed')
    result["cleanup_confirmed"] = True
    if time.monotonic() > deadline:
        result["outcome"] = "timeout"
    return result
