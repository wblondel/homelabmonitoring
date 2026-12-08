#!/bin/sh
# Owns the network stack that one service runs in, and firewalls it. Whatever is not
# listed on the command line is refused, in both directions.
#
#   --serve PORT             accept connections to PORT from the internal networks
#   --publish PORT           accept connections to PORT from anywhere (a published port)
#   --device PROTO:IP:PORT   connect out to this device
#   --peer PORT              connect out to PORT on the internal networks
#
# "Outside" is the interface holding the default route: the LAN, this Mac and the
# internet are all behind it. The other interfaces are internal Docker networks.
set -eu

fail() {
	echo "netguard: $1" >&2
	exit 1
}

outside=$(ip -4 route show default | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n 1)
[ -n "$outside" ] || fail "no default route"

input=
output=
while [ $# -gt 0 ]; do
	[ $# -ge 2 ] || fail "$1 needs a value"
	case "$1" in
	--serve) input="$input
		iifname != \"$outside\" tcp dport $2 accept" ;;
	--publish) input="$input
		tcp dport $2 accept" ;;
	--device)
		IFS=: read -r protocol address port <<EOF
$2
EOF
		output="$output
		ip daddr $address $protocol dport $port accept" ;;
	--peer) output="$output
		oifname != \"$outside\" tcp dport $2 accept" ;;
	*) fail "unknown option $1" ;;
	esac
	shift 2
done

# All or nothing: with a mistake in a rule, none is loaded and the container exits, so the
# service that depends on it never starts.
nft -f - <<EOF
table inet netguard {
	chain input {
		type filter hook input priority filter; policy drop;
		iifname "lo" accept
		ct state established,related accept$input
	}
	chain forward {
		type filter hook forward priority filter; policy drop;
	}
	chain output {
		type filter hook output priority filter; policy drop;
		oifname "lo" accept
		ct state established,related accept$output
		reject
	}
}
EOF
echo "netguard: firewall in place"

trap 'exit 0' TERM INT
while :; do
	sleep 86400 &
	wait $!
done
