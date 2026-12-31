FROM ubuntu:24.04

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl gcc gdb libbz2-dev libc6-dev libffi-dev liblzma-dev libreadline-dev \
        libsqlite3-dev libssl-dev make pkg-config python3 python3-pygments uuid-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

COPY build.sh /opt/spyc/app/
COPY cpython /opt/spyc/app/cpython
RUN /opt/spyc/app/build.sh /opt/spyc

COPY spyc /opt/spyc/app/
COPY spyc_inside /opt/spyc/app/spyc_inside
ENV LANG=C.UTF-8 TERM=xterm-256color PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
ENTRYPOINT ["/opt/spyc/app/spyc"]
