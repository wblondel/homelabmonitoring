#!/bin/sh
# Checks that the running stack still has the protections the README describes.
#   scripts/check.sh          the containers, their firewalls and the Freebox app
#   scripts/check.sh --scan   also lists known vulnerabilities that have a fix, per image
set -eu
cd "$(dirname "$0")/.."

SCANNER=anchore/grype:v0.122.1@sha256:661583704a253c0448ed63998b5ea2cd9d5a76ee71eedc4aed439b8ce3e93a1c

case "${1:-}" in
"" | --scan) ;;
*)
	echo "usage: $0 [--scan]" >&2
	exit 2
	;;
esac

failed=0
ok() { echo "  ok    $1"; }
bad() {
	echo "  FAIL  $1"
	failed=1
}

python=$(docker compose config --images | grep chainguard/python)
running=$(docker compose ps --status running --services)
id_of() { docker compose ps -q "$1"; }

echo "Containers"
for service in $(docker compose config --services); do
	echo "$running" | grep -qx "$service" || echo "  note  $service is not running"
done
for service in $running; do
	settings=$(docker inspect "$(id_of "$service")" --format \
		'{{.HostConfig.ReadonlyRootfs}} {{.HostConfig.Privileged}} {{.HostConfig.CapDrop}} {{.HostConfig.CapAdd}} {{.HostConfig.SecurityOpt}} {{if .Config.User}}non-root{{else}}root{{end}}')
	case "$service" in
	*-net) wanted="true false [ALL] [CAP_NET_ADMIN] [no-new-privileges:true] root" ;;
	*) wanted="true false [ALL] [] [no-new-privileges:true] non-root" ;;
	esac
	[ "$settings" = "$wanted" ] || bad "$service: $settings"
	published=$(docker inspect "$(id_of "$service")" --format '{{range .HostConfig.PortBindings}}{{range .}}{{.HostIp}}:{{.HostPort}} {{end}}{{end}}')
	[ -z "$published" ] || [ "$service $published" = "grafana-net 127.0.0.1:3000 " ] || bad "$service publishes $published"
	! docker inspect "$(id_of "$service")" --format '{{range .Mounts}}{{.Source}} {{end}}' | grep -q docker.sock || bad "$service has the Docker socket"
done
[ "$failed" = 1 ] || ok "read-only, unprivileged, non-root except the firewalls; one port, on this Mac only"

echo "Secrets"
environments=$(for id in $(docker compose ps -q); do docker inspect "$id" --format '{{range .Config.Env}}{{println .}}{{end}}'; done)
leaked=0
for file in secrets/*; do
	case "$file" in
	*.yml) value=$(sed -n "s/^ *community: '\(.*\)'$/\1/p" "$file") ;;
	*) value=$(cat "$file") ;;
	esac
	if [ -n "$value" ] && printf '%s' "$environments" | grep -qF -- "$value"; then
		bad "$file is visible in a container's environment"
		leaked=1
	fi
done
[ "$leaked" = 1 ] || ok "none is visible in docker inspect"

echo "Firewalls (nothing below may be reachable)"
mac=$(docker run --rm "$python" -c 'import socket; print(socket.gethostbyname("host.docker.internal"))')
router=$(sed -n 's/^address = "\(.*\)"$/\1/p' freebox/config.toml)
for guard in $(echo "$running" | grep -- '-net$'); do
	if docker run --rm -i --network "container:$(id_of "$guard")" "$python" -I - \
		"internet=1.1.1.1:443" "this-Mac=$mac:3000" "router-web-page=$router:80" <<'EOF'; then
import socket, sys
reached = []
for item in sys.argv[1:]:
    name, address = item.split("=")
    host, port = address.rsplit(":", 1)
    try:
        socket.create_connection((host, int(port)), timeout=4).close()
        reached.append(name)
    except OSError:
        pass
try:
    socket.getaddrinfo("example.com", 443)
    reached.append("outside-name-lookups")
except OSError:
    pass
print(" ".join(reached), end="")
sys.exit(bool(reached))
EOF
		ok "$guard: the internet, this Mac, the router's web page and outside names are blocked"
	else
		echo
		bad "$guard lets the above through"
	fi
done

echo "Mutual TLS"
if docker run --rm -i --network "container:$(id_of grafana-net)" -v "$PWD/certs:/certs:ro" "$python" -I - <<'EOF'; then
import json, ssl, sys, urllib.request
url = "https://prometheus:9090/api/v1/query?query=up"
context = ssl.create_default_context(cafile="/certs/internal-ca.crt")
try:
    urllib.request.urlopen(url, context=context, timeout=10)
    sys.exit("  Prometheus answered without a client certificate")
except OSError:
    pass
context.load_cert_chain("/certs/grafana-client.crt", "/certs/grafana-client.key")
result = json.load(urllib.request.urlopen(url, context=context, timeout=10))["data"]["result"]
down = [series["metric"]["job"] for series in result if series["value"][1] != "1"]
if down or len(result) < 4:
    print(f"  note  targets down: {', '.join(down) or 'some have not been read yet'}")
else:
    print("  ok    all its targets answer")
EOF
	ok "Prometheus refuses callers without a certificate"
else
	bad "see above"
fi

echo "Freebox app"
if docker run --rm -i --user 65534:65534 --add-host "mafreebox.freebox.fr:$router" \
	-v homelabmonitoring_freebox-data:/data:ro -v "$PWD/freebox/freebox-roots.pem:/roots.pem:ro" "$python" -I - <<'EOF'; then
import hashlib, hmac, json, ssl, sys, urllib.request
context = ssl.create_default_context(cafile="/roots.pem")
# Free's certificates lack a field that Python's strict mode insists on. The chain and the
# host name are still verified.
context.verify_flags &= ~ssl.VERIFY_X509_STRICT

def call(path, data=None, headers={}):
    body = None if data is None else json.dumps(data).encode()
    request = urllib.request.Request("https://mafreebox.freebox.fr/api/v8/" + path, body, headers)
    with urllib.request.urlopen(request, context=context, timeout=10) as response:
        return json.load(response).get("result")

token = open("/data/token.dat").read().strip()
challenge = call("login/")["challenge"]
proof = hmac.new(token.encode(), challenge.encode(), hashlib.sha1).hexdigest()
session = call("login/session/", {"app_id": "fr.freebox.prometheus.exporter", "password": proof})
call("login/logout/", {}, {"X-Fbx-App-Auth": session["session_token"]})
granted = sorted(name for name, value in session["permissions"].items() if value)
if granted:
    sys.exit("  granted: " + ", ".join(granted))
EOF
	ok "its token has no permission beyond reading status"
else
	bad "turn its permissions off in Freebox OS: Settings > Access management > Applications"
fi

if [ "${1:-}" = --scan ]; then
	echo "Known vulnerabilities with a fix available (High and Critical)"
	work=$(mktemp -d)
	trap 'rm -rf "$work"' EXIT
	scan() {
		docker run --rm -e GRYPE_CHECK_FOR_APP_UPDATE=false -e GRYPE_DB_CACHE_DIR=/db \
			-v homelabmonitoring-scanner-db:/db -v "$work:/in:ro" "$SCANNER" "$@" --only-fixed
	}
	platform="linux/$(docker version --format '{{.Server.Arch}}')"
	# Downloaded images are scanned from their registry, the ones built here from an export.
	# Each export gets its own name: a reused one can be read stale through file sharing.
	scan_image() {
		case "$1" in
		*@sha256:*) scan "registry:$1" --platform "$platform" ;;
		*) docker save "$1" -o "$work/$2.tar" && scan "docker-archive:/in/$2.tar" ;;
		esac
	}
	number=0
	for image in $(docker compose config --images | sort -u); do
		number=$((number + 1))
		echo "  ${image%@*}"
		if report=$(scan_image "$image" "$number" 2>"$work/errors"); then
			findings=$(printf '%s\n' "$report" | grep -E ' (High|Critical) ' || true)
			printf '%s\n' "${findings:-none}" | sed 's/^/      /'
		else
			bad "could not scan it: $(grep -v '^[[:space:]]*$' "$work/errors" | tail -n 1)"
		fi
	done
fi

echo
[ "$failed" = 0 ] && echo "All checks passed." || echo "Some checks failed."
exit "$failed"
