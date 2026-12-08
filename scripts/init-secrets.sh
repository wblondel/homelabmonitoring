#!/bin/sh
# Creates the secrets the stack uses, one file each, in ./secrets. Only missing ones are
# created: to change one, delete its file and run this again.
#
# Files rather than environment variables, which "docker inspect" shows to anyone.
set -eu

cd "$(dirname "$0")/.."
umask 077
mkdir -p secrets
chmod 700 secrets

trap '[ ! -t 0 ] || stty echo' EXIT
trap 'exit 1' INT TERM

# ask <what>: reads a value into $value without showing it
ask() {
	value=
	while [ -z "$value" ]; do
		printf '%s: ' "$1" >&2
		[ ! -t 0 ] || stty -echo
		IFS= read -r value || exit 1
		[ ! -t 0 ] || stty echo
		echo >&2
	done
}

# save <file> <content>. The files must be readable by the unprivileged users inside the
# containers, which each get only their own. The directory keeps other Mac users out.
save() {
	printf '%s' "$2" >"secrets/$1"
	chmod 644 "secrets/$1"
}

if [ ! -s secrets/snmp_auth.yml ]; then
	ask "SNMP community of the switch"
	save snmp_auth.yml "auths:
  swos_v2:
    version: 2
    community: '$(printf '%s' "$value" | sed "s/'/''/g")'
"
fi

if [ ! -s secrets/powerline_password ]; then
	ask "Web password of the powerline adapters (use one you use nowhere else)"
	save powerline_password "$value"
fi

if [ ! -s secrets/grafana_admin_password ]; then
	save grafana_admin_password "$(openssl rand -base64 24)"
	echo "New Grafana password written to secrets/grafana_admin_password"
fi

# Encrypts what Grafana stores. Its default is a public value.
[ -s secrets/grafana_secret_key ] || save grafana_secret_key "$(openssl rand -hex 32)"

echo "Secrets are in place."
