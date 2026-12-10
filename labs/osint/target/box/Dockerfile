# The OSINT lab's box. Built on the pinned Python base with no network, like every box the
# catalogue has: nothing is installed. One program is copied in, with the pages it serves
# (sites/) and the records it answers from (data/), all of them written by ../../build.py.
#
# What a cadet finds: 80/tcp, where one server plays every web site of an invented
# internet and tells them apart by the Host header; 43/tcp, a WHOIS server for its domains;
# 53/udp and 53/tcp, the name server for its zones.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
COPY server.py /opt/lab/server.py
COPY data/ /opt/lab/data/
COPY sites/ /opt/lab/sites/
# The base image ships the standard library as source, and a read-only box can never write
# the compiled form. Importing the server once here compiles everything it uses into this
# layer, so the box starts in a fraction of a second on its half processor.
RUN cd /opt/lab && python3 -c "import server"
EXPOSE 43 53 53/udp 80
# The runner waits for this before it tells a cadet their box is ready, and plants the
# flags after it. server.py writes /tmp/ready once all four sockets are bound.
HEALTHCHECK --start-period=20s --start-interval=250ms --interval=60s --timeout=3s --retries=3 \
    CMD ["test", "-f", "/tmp/ready"]
CMD ["python3", "/opt/lab/server.py"]
