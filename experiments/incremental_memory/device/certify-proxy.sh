#!/usr/bin/env bash
# Worker-only disposable validation. Never execute this on the AGT control plane.
set -euo pipefail
test "$(git rev-parse HEAD)" = "${1:?exact published source SHA required}"
test "${GITHUB_ACTIONS:-}" = true
name="andy-m2-proxy-${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
proxy_image='ubuntu/squid@sha256:c00d84ee3376797a1d7f709bd4d8de2903299dc859e0aa4026632d2c4fc3ed22'
python_image='python@sha256:8d9d0b8bcf6506481eae4907c18f5e3e7902e629f5f6d684f9e7c32e85e3ddf0'
folder="$PWD/experiments/incremental_memory/device"
made_internal=0; made_egress=0; made_proxy=0
cleanup() {
  code=$?
  if test "$code" != 0 && test "$made_proxy" = 1; then docker logs --tail 20 "$name"; fi
  if test "$made_proxy" = 1; then docker rm -f "$name" >/dev/null; fi
  if test "$made_internal" = 1; then docker network rm "$name-internal" >/dev/null; fi
  if test "$made_egress" = 1; then docker network rm "$name-egress" >/dev/null; fi
}
trap cleanup EXIT
docker pull "$proxy_image"
docker pull "$python_image"
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --user 584792:584792 --tmpfs /tmp --entrypoint /usr/sbin/squid-gnutls \
  -v "$folder/certificates.squid.conf:/etc/squid/squid.conf:ro" "$proxy_image" -k parse
docker network create --internal "$name-internal" >/dev/null
made_internal=1
docker network create "$name-egress" >/dev/null
made_egress=1
docker create --name "$name" --network "$name-egress" --read-only --cap-drop ALL \
  --security-opt no-new-privileges --user 584792:584792 --tmpfs /tmp \
  --memory 128m --cpus 0.25 --entrypoint /usr/sbin/squid-gnutls \
  -v "$folder/certificates.squid.conf:/etc/squid/squid.conf:ro" \
  "$proxy_image" -N -f /etc/squid/squid.conf >/dev/null
made_proxy=1
docker network connect --alias certificate-proxy "$name-internal" "$name"
docker start "$name" >/dev/null
docker run --rm -i --network "$name-internal" --dns 127.0.0.1 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 128m --cpus 0.5 \
  -e HTTPS_PROXY=http://certificate-proxy:3128 "$python_image" python - <<'PY'
import http.client
import json
import socket
import time
import urllib.request

for attempt in range(20):
    try:
        with socket.create_connection(("certificate-proxy", 3128), timeout=1):
            break
    except OSError:
        if attempt == 19:
            raise
        time.sleep(0.5)
for target in ("127.0.0.1:443", "169.254.169.254:443", "example.invalid:443",
               "www.googleapis.com:80", "www.googleapis.com.example.invalid:443"):
    connection = http.client.HTTPConnection("certificate-proxy", 3128, timeout=5)
    connection.request("CONNECT", target)
    assert connection.getresponse().status == 403, target
    connection.close()
print("Five unauthorized CONNECT destinations rejected: PASS")
connection = http.client.HTTPConnection("certificate-proxy", 3128, timeout=5)
connection.request("GET", "http://www.googleapis.com/oauth2/v1/certs")
assert connection.getresponse().status == 403
connection.close()
with urllib.request.urlopen("https://www.googleapis.com/oauth2/v1/certs", timeout=15) as response:
    certificates = json.load(response)
    assert response.status == 200 and isinstance(certificates, dict) and certificates
    assert all(value.startswith("-----BEGIN CERTIFICATE-----") for value in certificates.values())
print("Verified HTTPS retrieval of public Google certificates through restricted proxy: PASS")
PY
