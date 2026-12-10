# The range-check box. Built on the pinned Python base with no network, like every box the
# catalogue has: nothing is installed, one file is copied in.
#
# What a cadet finds: a web page on 80 that says two more ports are open, a check-in service
# on one of them that hands back a flag planted for that cadet alone, and a service on the
# other that asks five sums faster than anybody types.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN mkdir -p /opt/lab/flags
COPY server.py /opt/lab/server.py
EXPOSE 80 4747 9009
CMD ["python3", "/opt/lab/server.py"]
