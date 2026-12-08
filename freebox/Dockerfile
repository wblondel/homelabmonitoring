# freebox-exporter-rs 0.0.29, built from its pinned release commit with two changes:
#
# 1. The published arm64 image segfaults on most starts, because its logging library
#    gives a thread a 1 KiB stack. "dont_minimize_extra_stacks" turns that off.
# 2. Its plain-HTTP port is hard-coded to every interface. It is bound to loopback so
#    that the TLS proxy is the only way in.
FROM rust:1-alpine@sha256:18f976945a72e7862f00f6aa3b3c96e4abb0db4316dbb098498b0eb1b936c915 AS build
RUN apk add --no-cache build-base cmake git perl
WORKDIR /src
RUN git init -q . \
 && git fetch -q --depth 1 https://github.com/shackerd/freebox-exporter-rs f2922c8e0ee38772412f3de8c907e25e99658226 \
 && git remote add origin https://github.com/shackerd/freebox-exporter-rs \
 && git checkout -q FETCH_HEAD \
 && git submodule update -q --init --depth 1 # pinned by the release commit
RUN sed -i '/^flexi_logger = /a\    "dont_minimize_extra_stacks",' Cargo.toml \
 && grep -q dont_minimize_extra_stacks Cargo.toml
RUN sed -i 's/"0\.0\.0\.0:{}"/"127.0.0.1:{}"/' src/core/prometheus.rs \
 && grep -q '"127.0.0.1:{}"' src/core/prometheus.rs
# --locked: dependency versions and checksums exactly as released.
RUN cargo build --release --locked && mkdir /data

FROM scratch
COPY --from=build /src/target/release/freebox-exporter-rs /freebox-exporter-rs
COPY --from=build --chown=65534:65534 /data /data
USER 65534:65534
ENTRYPOINT ["/freebox-exporter-rs"]
