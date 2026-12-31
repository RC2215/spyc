FROM ubuntu:24.04 AS build

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl gcc libbz2-dev libc6-dev libffi-dev liblzma-dev libreadline-dev \
        libsqlite3-dev libssl-dev make pkg-config python3 uuid-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

# certificates.crt is optional: the spyc command adds the certificates that the machine trusts. They stay in this stage.
COPY build.sh certificates.cr[t] /build/
COPY cpython /build/cpython
RUN /build/build.sh /opt/spyc

FROM ubuntu:24.04

# The libraries are the runtime halves of the -dev packages above. gdb brings most of them, but CPython needs them all.
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates gdb libbz2-1.0 libffi8 liblzma5 libncursesw6 libreadline8t64 \
        libsqlite3-0 libssl3t64 libuuid1 python3 python3-pygments zlib1g \
    && rm -rf /var/lib/apt/lists/*

# The same path as in the build: the debug information names the source files by it.
COPY --from=build /opt/spyc /opt/spyc
COPY spyc /opt/spyc/app/
COPY spyc_inside /opt/spyc/app/spyc_inside
ENV LANG=C.UTF-8 TERM=xterm-256color PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
ENTRYPOINT ["/opt/spyc/app/spyc"]
