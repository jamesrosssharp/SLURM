FROM ubuntu:22.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential clang bison flex gawk git ca-certificates pkg-config \
    libreadline-dev tcl-dev libffi-dev zlib1g-dev python3 python3-pip \
    libboost-system-dev libboost-python-dev libboost-filesystem-dev graphviz xdot cmake \
 && rm -rf /var/lib/apt/lists/*
ARG COMMIT=3c0f3504c60198a52148f
WORKDIR /src
RUN git clone https://github.com/YosysHQ/yosys.git yosys
WORKDIR /src/yosys
RUN git checkout $COMMIT && git log -1 --format='%H %cd %s' && git submodule update --init --recursive
RUN make config-gcc && make -j"$(nproc)" && make install
RUN yosys -V && yosys -p 'help synth_ice40' | head -5
