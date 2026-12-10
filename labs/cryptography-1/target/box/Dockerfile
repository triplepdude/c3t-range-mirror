# The Cryptography I box. Built on the pinned Python base with no network, like every box
# the catalogue has: nothing is installed, one file is copied in.
#
# What a cadet finds: one web service on port 80 with three pages, each a flag planted for
# that cadet alone and then encoded or XORed on the way out. The work is done in the
# workspace, not here.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN mkdir -p /opt/lab/flags
COPY server.py /opt/lab/server.py
EXPOSE 80
# The runner waits for this before it tells a cadet their box is ready, and the file is
# written only once the port is bound.
HEALTHCHECK --start-period=20s --start-interval=250ms --interval=60s --timeout=3s --retries=3 \
    CMD ["test", "-f", "/tmp/ready"]
CMD ["python3", "/opt/lab/server.py"]
