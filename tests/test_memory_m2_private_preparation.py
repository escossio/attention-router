"""Bounded local preparation tests: no runtime, database or provider is contacted."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest

from experiments.incremental_memory.device.prepare_private import prepare


@unittest.skipUnless(shutil.which("keytool"), "local JDK keytool required")
class PrivatePreparationTest(unittest.TestCase):
    def test_real_signer_permissions_and_no_rotation(self):
        with tempfile.TemporaryDirectory(dir="/var/tmp") as directory:
            target = Path(directory) / "private"
            receipt = prepare(target, "andy-lab.example.invalid")
            self.assertEqual(receipt["package"], "io.github.escossio.andy.lab")
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o700)
            for path in target.iterdir():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600, path.name)
            cert = (target / "lab-signing.der").read_bytes()
            self.assertEqual(receipt["signer_sha256"], hashlib.sha256(cert).hexdigest())
            config = json.loads((target / "config.json").read_text())
            self.assertEqual(config["google_audience"], "")
            self.assertEqual(config["allowed_subjects"], [])
            self.assertNotEqual(config["issuer_dsn"], config["reader_dsn"])
            self.assertNotIn(config["lab_admin_secret"], json.dumps(receipt))
            routing = json.loads((target / "tunnel-routing.json").read_text())
            self.assertEqual(routing["ingress"][-1], {"service": "http_status:404"})
            self.assertEqual(routing["ingress"][0]["service"], "unix:/run/andy-memory-m2/http/app.sock")
            rule = json.loads((target / "cloudflare-block-rule.json").read_text())
            self.assertEqual(rule["expression"], '(http.host eq "andy-lab.example.invalid")')
            self.assertEqual(rule["action"], "block")
            before = {p.name: p.read_bytes() for p in target.iterdir()}
            with self.assertRaises(FileExistsError):
                prepare(target, "andy-lab.example.invalid")
            self.assertEqual(before, {p.name: p.read_bytes() for p in target.iterdir()})

    def test_refuses_git_public_parent_symlink_and_hostname_injection(self):
        with tempfile.TemporaryDirectory(dir="/var/tmp") as directory:
            root = Path(directory)
            (root / ".git").touch()  # Includes a linked worktree's .git file.
            with self.assertRaisesRegex(ValueError, "OUTSIDE_GIT"):
                prepare(root / "no", "andy-lab.example.invalid")
            (root / ".git").unlink()
            root.chmod(0o755)
            with self.assertRaisesRegex(ValueError, "PRIVATE_PARENT"):
                prepare(root / "no", "andy-lab.example.invalid")
            root.chmod(0o700)
            (root / "link").symlink_to(root, target_is_directory=True)
            with self.assertRaisesRegex(ValueError, "SYMLINK"):
                prepare(root / "link" / "no", "andy-lab.example.invalid")
            with self.assertRaisesRegex(ValueError, "HOSTNAME"):
                prepare(root / "no", 'lab.invalid") or true')
            self.assertFalse((root / "no").exists())


class TunnelCompositionTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("docker"), "Docker Compose CLI required; no daemon used")
    def test_inert_composition_keeps_database_offline_and_publishes_no_port(self):
        values = {
            "LAB_CORE_IMAGE": "sha256:" + "a" * 64,
            "LAB_POSTGRES_IMAGE": "postgres@sha256:" + "b" * 64,
            "LAB_HTTP_DIRECTORY": "/run/andy-memory-m2/http",
            "LAB_PRIVATE_CONFIG": "/protected/example/config.json",
            "LAB_DB_PASSWORD_FILE": "/protected/example/db-password",
            "LAB_VERIFIER_PROXY": "http://certificate-proxy:3128",
            "LAB_TLS_IMAGE": "unused:inert",
            "LAB_TLS_DIRECTORY": "/protected/unused",
        }
        result = subprocess.run(
            ["docker", "compose", "-f", "experiments/incremental_memory/device/compose.tunnel.yaml",
             "--profile", "authorized-device", "config", "--format", "json"],
            env={**os.environ, **values}, check=True, capture_output=True, text=True, timeout=15,
        )
        config = json.loads(result.stdout)
        self.assertEqual(set(config["services"]), {"core", "db", "socket-init", "certificate-proxy"})
        self.assertEqual(config["services"]["core"]["pull_policy"], "never")
        self.assertEqual(config["services"]["db"]["network_mode"], "none")
        self.assertTrue(config["networks"]["lab"]["internal"])
        self.assertEqual(set(config["services"]["core"]["networks"]), {"lab"})
        self.assertEqual(config["services"]["core"]["dns"], ["127.0.0.1"])
        proxy = config["services"]["certificate-proxy"]
        self.assertEqual(proxy["sysctls"]["net.ipv4.ip_forward"], "0")
        for service in config["services"].values():
            self.assertFalse(service.get("ports"))
            self.assertEqual(service["restart"], "no")
            for volume in service["volumes"]:
                if volume["target"] == "/http":
                    self.assertEqual(volume["type"], "bind")
                    self.assertFalse(volume["bind"].get("create_host_path", False))
