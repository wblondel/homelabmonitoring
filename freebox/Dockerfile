# freebox-exporter-rs 0.0.29, built from its pinned release commit with three changes:
#
# 1. The published arm64 image segfaults on most starts, because its logging library
#    gives a thread a 1 KiB stack. "dont_minimize_extra_stacks" turns that off.
# 2. Its plain-HTTP port is hard-coded to every interface. It is bound to loopback so
#    that the TLS proxy is the only way in.
# 3. Dependencies with published advisories are moved to their fixed versions.
FROM rust:1-alpine@sha256:18f976945a72e7862f00f6aa3b3c96e4abb0db4316dbb098498b0eb1b936c915 AS build
RUN apk add --no-cache build-base cargo-auditable cmake git perl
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
RUN cargo update --precise 1.0.103 anyhow \
 && cargo update --precise 0.12.1 block-buffer@0.12.0 \
 && cargo update --precise 0.4.4 ctutils \
 && cargo update --precise 0.4.16 h2 \
 && cargo update --precise 0.11.19 quinn-proto \
 && cargo update --precise 0.5.16 quinn-udp \
 && cargo update --precise 1.1.6 rustix@1.1.4 \
 && cargo update --precise 1.0.157 serde_json \
 && cargo update --precise 2.5.9 url \
 && cargo update --precise 1.0.10 webpki-root-certs
# --locked: build exactly what the lock file now says, checksums included. "auditable"
# records the dependency list inside the program, so that scanners can check it.
RUN cargo auditable build --release --locked && mkdir /data

FROM scratch
COPY --from=build /src/target/release/freebox-exporter-rs /freebox-exporter-rs
COPY --from=build --chown=65534:65534 /data /data
USER 65534:65534
ENTRYPOINT ["/freebox-exporter-rs"]
