#!/bin/sh
# Creates a private CA and the certificates the stack uses, in ./certs.
# The CA key only exists in a temporary directory and is deleted on exit, so nothing
# else can ever be signed by this CA. Renewing means running this again with --force.
set -eu

cd "$(dirname "$0")/.."
DAYS=824 # macOS rejects server certificates valid for more than 825 days

if [ -e certs/ca.crt ] && [ "${1:-}" != "--force" ]; then
	echo "certs/ already exists. Run with --force to replace it." >&2
	exit 1
fi

umask 077
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/out"

newkey() { openssl ecparam -name prime256v1 -genkey -noout -out "$1"; }

# Name constraints: even once trusted on your Mac, this CA cannot vouch for other sites.
cat >"$tmp/ca.cnf" <<EOF
[req]
distinguished_name = dn
prompt = no
x509_extensions = ext
[dn]
CN = HomelabMonitoring local CA $(date +%Y-%m-%d)
[ext]
basicConstraints = critical, CA:TRUE, pathlen:0
keyUsage = critical, keyCertSign
subjectKeyIdentifier = hash
nameConstraints = critical, permitted;DNS:localhost, permitted;DNS:grafana, permitted;DNS:prometheus, permitted;DNS:snmp-exporter, permitted;IP:127.0.0.1/255.255.255.255
EOF
newkey "$tmp/ca.key"
openssl req -new -x509 -sha256 -days "$DAYS" -key "$tmp/ca.key" -config "$tmp/ca.cnf" -out "$tmp/out/ca.crt"

# issue <file name> <serverAuth|clientAuth> <subjectAltName>
issue() {
	newkey "$tmp/out/$1.key"
	openssl req -new -sha256 -key "$tmp/out/$1.key" -subj "/CN=$1" -out "$tmp/$1.csr"
	cat >"$tmp/$1.ext" <<EOF
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature
extendedKeyUsage = $2
subjectAltName = $3
authorityKeyIdentifier = keyid
EOF
	openssl x509 -req -sha256 -days "$DAYS" -in "$tmp/$1.csr" \
		-CA "$tmp/out/ca.crt" -CAkey "$tmp/ca.key" -set_serial "0x$(openssl rand -hex 16)" \
		-extfile "$tmp/$1.ext" -out "$tmp/out/$1.crt" 2>/dev/null
}

issue grafana serverAuth "DNS:localhost, DNS:grafana, IP:127.0.0.1"
issue grafana-client clientAuth "DNS:grafana"
issue prometheus serverAuth "DNS:prometheus"
issue prometheus-client clientAuth "DNS:prometheus"
issue snmp-exporter serverAuth "DNS:snmp-exporter"

rm -rf certs
mv "$tmp/out" certs
# The directory keeps other Mac users out. The files must be readable by the
# unprivileged users inside the containers, which each get only their own keys.
chmod 700 certs
chmod 644 certs/*
echo "Certificates written to certs/, valid for $DAYS days."
