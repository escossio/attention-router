#!/usr/bin/python3 -I
"""Fixed CI04 staging snapshot, accepts only the exact panel request."""
import hashlib
import os
import re
import subprocess
import sys

EXPECTED = "05604caed6a4843eba836572e459da75e19b905735e30f4200b6582be61a01fe"
METRICS = "\nprintf '__IDENTITY__\\n'\ncat /proc/sys/kernel/random/boot_id\nprintf '__PROC__\\n'\ngrep -E '^cpu[0-9]* ' /proc/stat\nprintf '__MEM__\\n'\ngrep -E '^Mem(Total|Available):' /proc/meminfo || true\nprintf '__TEMP__\\n'\nfor f in /sys/class/hwmon/hwmon*/temp*_input; do\n  [ -r \"$f\" ] || continue\n  d=\"$(dirname \"$f\")\"\n  name=\"$(cat \"$d/name\" 2>/dev/null || basename \"$d\")\"\n  value=\"$(cat \"$f\" 2>/dev/null || true)\"\n  metric=\"$(basename \"$f\")\"\n  label=\"$(cat \"${f%_input}_label\" 2>/dev/null || true)\"\n  printf '%s|%s|%s|%s\\n' \"$name\" \"$metric\" \"$label\" \"$value\"\ndone\nprintf '__TASK__\\n'\n"
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"}

def project(line):
    fields = line.split(None, 2)
    if len(fields) != 3 or not all(x.isdecimal() for x in fields[:2]):
        return None
    pid, elapsed, args = fields
    # Only fixed tokens, never the original command line or arbitrary arguments.
    runner = re.match(r"^(?:(?:/[^\s]+/)?(?:bash|sh)\s+)?(?:/[^\s]+/)?andy-ci-run\s+(?:(attention-router|andy-android)\s+)?([a-f0-9]{40})\s+(fast|python|transport|postgres|docker|android)(?:\s|$)", args)
    if runner:
        repo, sha, suite = runner.groups()
        return f"{pid} {elapsed} andy-ci-run {repo or 'attention-router'} {sha} {suite}"
    if re.match(r"^(?:/[^\s]+/)?python(?:[0-9]+(?:\.[0-9]+)*)?\s+-m\s+pytest(?:\s|$)", args) or re.match(r"^(?:/[^\s]+/)?pytest(?:\s|$)", args):
        return f"{pid} {elapsed} python -m pytest"
    if re.match(r"^(?:/[^\s]+/)?node\s+--test(?:\s|$)", args):
        return f"{pid} {elapsed} node --test"
    return None

def main():
    request = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    if hashlib.sha256(request.encode()).hexdigest() != EXPECTED or os.environ.get("SSH_TTY"):
        return 126
    subprocess.run(["/bin/bash", "--noprofile", "--norc", "-c", METRICS], env=ENV, check=True, timeout=3)
    output = subprocess.run(["/usr/bin/ps", "-u", "andy-ci", "-o", "pid=,etimes=,args="], env=ENV, capture_output=True, text=True, check=False, timeout=2)
    if output.returncode not in (0, 1):
        return 1
    rows = [v for line in output.stdout.splitlines() if (v := project(line))]
    for row in rows[:20]:
        print(row)
    return 0

if __name__ == "__main__":
    sys.exit(main())
