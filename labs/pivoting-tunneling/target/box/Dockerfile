# The pivoting lab's box: one image, started three times as jump, app and vault.
#
# This is the one lab image that needs the internet to build (lab.yml says network: true).
# The night is SSH forwarding and it has to be the real sshd, which the pinned Python base
# does not carry. iproute2 is here for `ss`, because the guide's test of a forward is
# "run ss -ltn on the host that is supposed to be listening", and procps so that a cadet
# can find and stop a tunnel tool they left running. Nothing else is installed.
#
# First, and in a layer of its own, so that editing lab.py never fetches a package again.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN apt-get update \
    && apt-get install -y --no-install-recommends openssh-server iproute2 procps \
    && rm -rf /var/lib/apt/lists/*
# The account a cadet is given, on jump and on app. Its password is in the lab's scenario.
#
# Host keys are made here, once, so every box of this image presents the same ones: a cadet
# who runs `c3t reset` is not met with "REMOTE HOST IDENTIFICATION HAS CHANGED".
#
# /opt/lab is root's alone. The cadet has a shell on two of these hosts, the runner plants
# the flags under /opt/lab/flags on jump, and the key that seals them on their way inward
# is made here and never leaves the image.
#
# python3 and perl are taken away from everybody but root. A jump host with an interpreter
# on it is not a host you need a tunnel for: a cadet could fetch every page from a shell
# there, or listen on a port there, and never forward anything. The services run as root
# and are not affected.
RUN useradd --create-home --shell /bin/bash analyst \
    && echo 'analyst:harbor-27' | chpasswd \
    && ssh-keygen -A \
    && mkdir -p /opt/lab/flags /run/sshd \
    && chmod 700 /opt/lab /opt/lab/flags \
    && python3 -c "import secrets; open('/opt/lab/key', 'w').write(secrets.token_hex(32))" \
    && chmod 600 /opt/lab/key \
    && chmod 750 "$(readlink -f "$(command -v python3)")" "$(readlink -f "$(command -v perl)")"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY lab.py /opt/lab/lab.py
EXPOSE 22 8080 9090 7443 5140/udp
# The runner waits for this before it starts the next host, and for all three before it
# tells a cadet the box is ready. Each role writes the file once every port it owns is bound
# and, on jump, once sshd has answered.
HEALTHCHECK --start-period=20s --start-interval=250ms --interval=60s --timeout=3s --retries=3 \
    CMD ["test", "-f", "/tmp/ready"]
ENTRYPOINT ["python3", "/opt/lab/lab.py"]
