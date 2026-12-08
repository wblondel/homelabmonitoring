#!/bin/sh
# Creates the certificates the stack uses, in ./certs, from two private CAs:
#   ca.crt           the one you trust on your Mac; signs only Grafana's browser certificate
#   internal-ca.crt  used between containers; never added to your keychain
# A CA key only exists in a temporary directory and is deleted on exit, so nothing
# else can ever be signed by that CA.
#
# Without options, only what is missing gets created. Adding a service therefore renews
# the internal set and leaves the certificate you trusted alone.
#   --internal   renew the certificates used between containers
#   --force      renew everything (you then have to trust the new ca.crt again)
set -eu

cd "$(dirname "$0")/.."
DAYS=824 # macOS rejects server certificates valid for more than 825 days

SERVERS="prometheus snmp-exporter freebox-tls powerline-exporter" # certs/<name>.crt
CLIENTS="grafana prometheus"                                      # certs/<name>-client.crt

browser=no
internal=no
case "${1:-}" in
"") ;;
--internal) internal=yes ;;
--force) browser=yes internal=yes ;;
*)
	echo "usage: $0 [--internal|--force]" >&2
	exit 2
	;;
esac

for f in ca.crt grafana.crt grafana.key; do
	[ -f "certs/$f" ] || browser=yes
done
[ -f certs/internal-ca.crt ] || internal=yes
for n in $SERVERS; do
	[ -f "certs/$n.crt" ] && [ -f "certs/$n.key" ] || internal=yes
done
for n in $CLIENTS; do
	[ -f "certs/$n-client.crt" ] && [ -f "certs/$n-client.key" ] || internal=yes
done

if [ "$browser$internal" = nono ]; then
	echo "All certificates exist. Use --internal or --force to renew them."
	exit 0
fi

umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/out"

newkey() { openssl ecparam -name prime256v1 -genkey -noout -out "$1"; }

# make_ca <file name> <common name> [extra extension]
make_ca() {
	cat >"$tmp/$1.cnf" <<EOF
[req]
distinguished_name = dn
prompt = no
x509_extensions = ext
[dn]
CN = $2 $(date +%Y-%m-%d)
[ext]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign
subjectKeyIdentifier = hash
${3:-}
EOF
	newkey "$tmp/$1.key"
	openssl req -new -x509 -sha256 -days "$DAYS" -key "$tmp/$1.key" -config "$tmp/$1.cnf" -out "$tmp/out/$1.crt"
}

# issue <ca> <file name> <serverAuth|clientAuth> <subjectAltName>
issue() {
	newkey "$tmp/out/$2.key"
	openssl req -new -sha256 -key "$tmp/out/$2.key" -subj "/CN=$2" -out "$tmp/$2.csr"
	cat >"$tmp/$2.ext" <<EOF
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = $3
subjectAltName = $4
authorityKeyIdentifier = keyid
EOF
	openssl x509 -req -sha256 -days "$DAYS" -in "$tmp/$2.csr" \
		-CA "$tmp/out/$1.crt" -CAkey "$tmp/$1.key" -set_serial "0x$(openssl rand -hex 16)" \
		-extfile "$tmp/$2.ext" -out "$tmp/out/$2.crt" 2>/dev/null
}

if [ "$browser" = yes ]; then
	# Name constraints: even once trusted on your Mac, this CA cannot vouch for other sites.
	make_ca ca "HomelabMonitoring local CA" \
		"nameConstraints = critical, permitted;DNS:localhost, permitted;IP:127.0.0.1/255.255.255.255"
	issue ca grafana serverAuth "DNS:localhost, IP:127.0.0.1"
fi

if [ "$internal" = yes ]; then
	make_ca internal-ca "HomelabMonitoring internal CA"
	for n in $SERVERS; do issue internal-ca "$n" serverAuth "DNS:$n"; done
	for n in $CLIENTS; do issue internal-ca "$n-client" clientAuth "DNS:$n"; done
fi

# The directory keeps other Mac users out. The files must be readable by the
# unprivileged users inside the containers, which each get only their own keys.
mkdir -p certs
chmod 700 certs
chmod 644 "$tmp"/out/*
mv -f "$tmp"/out/* certs/

[ "$browser" = no ] || echo "New browser certificate: trust certs/ca.crt on your Mac (see README)."
[ "$internal" = no ] || echo "New internal certificates written."
echo "Run: docker compose up -d --force-recreate"
