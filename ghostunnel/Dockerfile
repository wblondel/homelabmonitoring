# ghostunnel 1.11.5, built from its release commit with a current Go toolchain, into an
# image that holds nothing but the program. Two changes: go-jose is moved to its patched
# version, and TLS 1.2 is refused (it has no option for that).
FROM golang:1.27.4-alpine@sha256:70bd7ddea8b6cbe5d6943cde279d6b67feb10cc924fb9100d1d8757c1575b280 AS build
RUN apk add --no-cache git
WORKDIR /src
RUN git init -q . \
 && git fetch -q --depth 1 https://github.com/ghostunnel/ghostunnel ab198e2d4b63e20c95e974f92d6d3386554a2eba \
 && git checkout -q FETCH_HEAD
RUN sed -i 's/\(MinVersion: *\)tls\.VersionTLS12,/\1tls.VersionTLS13,/' tls.go \
 && grep -q 'MinVersion: *tls\.VersionTLS13,' tls.go
# The release vendors its dependencies, so the copy is refreshed after the change.
RUN go get github.com/go-jose/go-jose/v4@v4.1.6 && go mod vendor
RUN CGO_ENABLED=0 go build -trimpath -ldflags "-s -w -X main.version=v1.11.5" -o /ghostunnel .

FROM scratch
COPY --from=build /ghostunnel /ghostunnel
USER 65532:65532
ENTRYPOINT ["/ghostunnel"]
