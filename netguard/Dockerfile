# The firewall each exporter and Grafana run behind: see guard.sh.
FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf
RUN apk upgrade --no-cache && apk add --no-cache nftables
COPY --chmod=755 guard.sh /guard.sh
ENTRYPOINT ["/guard.sh"]
