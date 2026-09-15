# section-capture-box: the box a section plan gets when it says `target: capture-box`.
#
# Built on the operator-approved base in /etc/c3t/ci-images.lock with no network at any
# point, like the other two. The capture this box hands out is written by make_capture.py
# during the build instead of downloaded, so the range can still rebuild it on a night
# when the internet is down.
#
# What a cadet finds, and why each of them is here:
#   a broadcast heartbeat on udp/9930    tcpdump and tshark against live traffic
#   HTTP Basic credentials inside it     credentials in the clear on a shared segment
#   a saved capture served over HTTP     the same story as a file, for Wireshark
#   a log spool behind those credentials replaying a credential recovered off the wire
#   a name parameter joined and opened   directory traversal, the weakness this box teaches
#
# The spool is filled with ordinary collector logging so that the endpoint has something
# honest to serve and so a cadet who reaches it has a reason to keep reading.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}

RUN set -eux; \
    useradd --system --shell /usr/sbin/nologin --no-create-home svc_capture; \
    mkdir -p /opt/drill/flags /opt/drill/captures /var/log/collector; \
    : > /var/log/collector/collector.log; \
    : > /var/log/collector/transfer.log; \
    for i in $(seq 1 40); do \
        echo "2026-10-22 17:1$((i % 6)):01 collector-02 agent[811]: spool scan /var/log/collector entries=3" >> /var/log/collector/collector.log; \
        echo "2026-10-22 17:1$((i % 6)):01 collector-02 agent[811]: peer announce udp/9930 seq=$i" >> /var/log/collector/collector.log; \
        echo "2026-10-22 17:1$((i % 6)):02 collector-02 agent[811]: fetch served path=/logs/fetch name=transfer.log user=svc_capture rc=200" >> /var/log/collector/collector.log; \
        echo "2026-10-22 17:1$((i % 6)):41 push transfer.log 8214 ok" >> /var/log/collector/transfer.log; \
    done; \
    printf '%s\n' \
        '2026-10-22 16:02:11 agent[790]: peer 10.71.4.33 did not answer, dropped from spool list' \
        '2026-10-22 16:44:52 agent[790]: rotate skipped, spool below threshold' \
        > /var/log/collector/agent.err; \
    chmod 0644 /var/log/collector/collector.log /var/log/collector/transfer.log /var/log/collector/agent.err

COPY deploy/targets/capture-box/chatter.py /opt/drill/chatter.py
COPY deploy/targets/capture-box/make_capture.py /opt/drill/make_capture.py
RUN python3 /opt/drill/make_capture.py /opt/drill/captures/collector-1022.pcap
COPY deploy/targets/capture-box/serve.py /opt/drill/serve.py
EXPOSE 80 9930/udp
CMD ["python3", "/opt/drill/serve.py"]
