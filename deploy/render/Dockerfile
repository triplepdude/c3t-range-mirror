# Renders a published deck to PDF so a browser can show it without PowerPoint.
#
# Its own image, and not a package on the host: BFE-Server runs no office suite, and a deck
# is the one artefact here built from text somebody else merged. Converting it inside a
# throwaway container with no network keeps LibreOffice off the platform and away from
# everything it could otherwise read.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN apt-get update \
    && apt-get install -y --no-install-recommends libreoffice-impress fonts-liberation \
       poppler-utils \
    && rm -rf /var/lib/apt/lists/*
# HOME has to be writable: LibreOffice refuses to start without a profile directory.
ENV HOME=/tmp
ENTRYPOINT ["soffice", "--headless", "--norestore", "--convert-to", "pdf", "--outdir", "/out"]
