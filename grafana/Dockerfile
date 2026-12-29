# Grafana without a shell or the data sources it normally bundles, plus the few plugins
# this project uses. They are installed here, at pinned versions, so that nothing is
# downloaded when Grafana starts. Grafana checks their signatures when it loads them.
FROM grafana/grafana:13.4.1@sha256:5733544633c2af3000acf7cb689848aaa9a87f8562d15e3f27b3f0f1341263a7 AS plugins
RUN grafana cli --pluginsDir /tmp/plugins plugins install prometheus 13.3.2 \
 && grafana cli --pluginsDir /tmp/plugins plugins install canvas 13.4.1 \
 && grafana cli --pluginsDir /tmp/plugins plugins install grafana-advisor-app 1.1.4 \
 && grafana cli --pluginsDir /tmp/plugins plugins install grafana-metricsdrilldown-app 3.2.0

FROM grafana/grafana:13.4.1-distroless-slim@sha256:abde81c094a37378d47156f47adf24136474622a7797bf5a18bf4aaf9d1b40c2
COPY --from=plugins /tmp/plugins /opt/grafana-plugins
ENV GF_PATHS_PLUGINS=/opt/grafana-plugins
