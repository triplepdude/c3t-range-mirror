# The Cryptography II box. Built on the pinned Python base with no network, like every box
# the catalogue has: nothing is installed, three files are copied in.
#
# What a cadet finds: one web service on port 80 that speaks JSON. Each page encrypts a flag
# planted for that cadet alone, with RSA or with AES, and each page gets one thing wrong.
#
#   server.py         the pages
#   aes.py            AES-128 in Python, because the base image has no crypto library and a
#                     build with no network cannot install one
#   rsa_public.json   the RSA public keys, made by ../../build.py. Public halves only: the
#                     box encrypts and never decrypts, so no private key is in the image
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN mkdir -p /opt/lab/flags
COPY server.py aes.py rsa_public.json /opt/lab/
# A cipher that does not match the published vectors fails the build, not the night.
RUN python3 -B -c "import sys; sys.path.insert(0, '/opt/lab'); import aes; aes.selftest()"
EXPOSE 80
# The runner waits for this before it tells a cadet their box is ready, and plants the flags
# after it. The file is written only once the port is bound and the cipher has been checked.
HEALTHCHECK --start-period=20s --start-interval=250ms --interval=60s --timeout=3s --retries=3 \
    CMD ["test", "-f", "/tmp/ready"]
CMD ["python3", "-B", "/opt/lab/server.py"]
