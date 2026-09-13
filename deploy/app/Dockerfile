ARG PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${PYTHON_IMAGE}
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /opt/c3t
COPY deploy/app/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && useradd -u 10001 -m c3t
COPY deploy/app /opt/c3t/app
# The plan validator and the published target list, because `c3t plan` validates what a
# Section Leader typed before it is stored, using the same module the pull request runs.
# Copies rather than imports: this image holds the application and nothing else of the tree.
COPY sectionplans.py /opt/c3t/app/sectionplans.py
COPY sections/TARGETS.yml /opt/c3t/app/sections/TARGETS.yml
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
