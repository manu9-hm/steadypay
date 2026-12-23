ARG BASE_IMAGE=python:3.13-slim
FROM ${BASE_IMAGE} AS build
COPY pyproject.toml /src/
COPY steadypay /src/steadypay
RUN python3 -m venv /venv && /venv/bin/pip install --no-cache-dir /src \
  && /venv/bin/pip uninstall --yes pip

FROM ${BASE_IMAGE}
# The running app never installs anything, and pip carries old copies of other libraries
RUN python3 -m pip uninstall --yes pip 2>/dev/null || true
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --from=build /venv /venv
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8080 9000
CMD ["uvicorn", "steadypay.api:app", "--host", "0.0.0.0", "--port", "8080", "--timeout-graceful-shutdown", "20"]
