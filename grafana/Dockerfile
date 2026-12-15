# Grafana without a shell or the data sources it normally bundles, plus the few plugins
# this project uses. They are installed here, at pinned versions, so that nothing is
# downloaded when Grafana starts. Grafana checks their signatures when it loads them.
FROM grafana/grafana:13.4.0@sha256:0dcf4655bb133fe9f477dadc16c89b28d3da234b4598221ea693c391ac0d68b2 AS plugins
RUN grafana cli --pluginsDir /tmp/plugins plugins install prometheus 13.3.2 \
 && grafana cli --pluginsDir /tmp/plugins plugins install canvas 13.4.1 \
 && grafana cli --pluginsDir /tmp/plugins plugins install grafana-advisor-app 1.1.4 \
 && grafana cli --pluginsDir /tmp/plugins plugins install grafana-metricsdrilldown-app 3.2.0

FROM grafana/grafana:13.4.0-distroless-slim@sha256:0f5bd28fe40d19592a66e501317e5b542e8d73a93edb69f78e84127ffd991fcc
COPY --from=plugins /tmp/plugins /opt/grafana-plugins
ENV GF_PATHS_PLUGINS=/opt/grafana-plugins
