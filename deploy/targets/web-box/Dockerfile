# section-web-box: the box a section plan gets when it says `target: web-box`.
#
# Same rules as linux-box: built on the approved base with no network, no package install,
# and nothing in it named by anybody outside this repository. See deploy/targets/catalogue.yml.
#
# What a cadet finds: a login that distinguishes a wrong password from a missing account, a
# search box that reflects its input, a session cookie that is visibly not random, a page
# linked only from an HTML comment, a robots.txt that names two paths, a redirect, and a
# server header that is lying about what it is.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN mkdir -p /opt/drill/flags
COPY deploy/targets/web-box/app.py /opt/drill/app.py
EXPOSE 80
CMD ["python3", "/opt/drill/app.py"]
