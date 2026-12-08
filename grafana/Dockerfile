# Grafana without a shell or the data sources it normally bundles, plus the few plugins
# this project uses. They are installed here, at pinned versions, so that nothing is
# downloaded when Grafana starts. Grafana checks their signatures when it loads them.
FROM grafana/grafana:13.3.2@sha256:81556409ba48b2b922e0adb69a2511337d8ba7578f11962eefa6149a2d815101 AS plugins
RUN grafana cli --pluginsDir /tmp/plugins plugins install prometheus 13.3.2 \
 && grafana cli --pluginsDir /tmp/plugins plugins install canvas 13.4.1 \
 && grafana cli --pluginsDir /tmp/plugins plugins install grafana-advisor-app 1.1.4 \
 && grafana cli --pluginsDir /tmp/plugins plugins install grafana-metricsdrilldown-app 3.2.0

FROM grafana/grafana:13.3.2-distroless-slim@sha256:1725b68be6b62d7e81c8bee7829b26775b74126647c3d1b19029add4050cb8c5
COPY --from=plugins /tmp/plugins /opt/grafana-plugins
ENV GF_PATHS_PLUGINS=/opt/grafana-plugins
