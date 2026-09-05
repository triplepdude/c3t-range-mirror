ARG PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE}
RUN apt-get update && apt-get install -y --no-install-recommends \
    docker.io libvirt-clients qemu-utils iptables bash ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir PyYAML==6.0.2
WORKDIR /opt/c3t
COPY deploy/runner /opt/c3t/runner
ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "runner.service"]
