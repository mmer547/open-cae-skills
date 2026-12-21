FROM python:3.12.12-slim-trixie
WORKDIR /opt/cae
RUN rm -f /etc/apt/sources.list.d/debian.sources && \
    echo 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261220T000000Z/ trixie main' >/etc/apt/sources.list && \
    apt-get update && apt-get install -y --no-install-recommends curl ca-certificates bzip2 openmpi-bin libmetis5 libgfortran5 libfftw3-double3 libglu1-mesa libgl1 liblapack3 libxrender1 libxt6t64 && \
    dpkg-query -W >/opt/cae/packages.lock
COPY containers/python.lock .
RUN pip install --no-cache-dir -r python.lock && pip check
RUN curl -fsSL https://micro.mamba.pm/api/micromamba/linux-64/2.10.0 -o mm.tar.bz2 && \
    echo '9a97976244929bbae28fb1fae504e74a3e7e6d1932870e3a03321f01b7fbd07b  mm.tar.bz2' | sha256sum -c - && \
    tar -C /usr/local -xjf mm.tar.bz2 bin/micromamba
COPY skills skills
COPY benchmarks benchmarks
COPY examples examples
RUN python skills/cae-execution-manager/scripts/setup.py env --cache /tmp/cache --install && \
    rm -rf /tmp/cache && useradd -m runner && mkdir runs && chown runner runs
USER runner
CMD ["bash","benchmarks/regression.sh","env","runs/regression"]
