# section-web-box: the box a section plan gets when it says `target: web-box`.
#
# Same rules as linux-box: built on the approved base with no network, no package install,
# and nothing in it named by anybody outside this repository. See deploy/targets/catalogue.yml.
#
# What a cadet finds: a login that distinguishes a wrong password from a missing account, a
# search box that reflects its input, a session cookie that is visibly not random, a page
# linked only from an HTML comment, a robots.txt that names two paths, a redirect, and a
# server header that is lying about what it is.
#
# The export directory below is what the one weakness on this box reads from: /export turns
# its `format` parameter into a file name under /opt/drill/export and never checks where the
# name leads. That is the only route from the cadet's network to a file here, so it is also
# the only reason a flag planted anywhere on this box can be retrieved at all.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN set -eux; \
    mkdir -p /opt/drill/flags /opt/drill/export; \
    printf 'id,item,qty\n1,batteries,40\n2,cable,12\n' > /opt/drill/export/inventory.csv; \
    printf '[{"id":1,"item":"batteries","qty":40},{"id":2,"item":"cable","qty":12}]\n' \
        > /opt/drill/export/inventory.json
COPY deploy/targets/web-box/app.py /opt/drill/app.py
EXPOSE 80
CMD ["python3", "/opt/drill/app.py"]
