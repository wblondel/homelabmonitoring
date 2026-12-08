# The firewall each exporter and Grafana run behind: see guard.sh.
FROM alpine:3.25@sha256:69447917796609cfd4bc55d0e4989e311549510ca3c5ee4eb768e25dce5f78bc
RUN apk upgrade --no-cache && apk add --no-cache nftables
COPY --chmod=755 guard.sh /guard.sh
ENTRYPOINT ["/guard.sh"]
