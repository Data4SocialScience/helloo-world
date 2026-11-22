# Production image for the API (docs/briefs/T1.md deliverable 8).
# Build context: the repository root (render.yaml dockerContext: .).
# Only the `app` package is copied; tests and test hooks never enter the image
# (IR-04; scripts/check_prod_build.py checks this file and the wheel).

FROM python:3.13-slim-bookworm@sha256:a5a7017efc5969e00ae2b91c8eb0631049a569652aa4ffc4501769049ae45c72 AS build
# uv 0.12.17, pinned by the digest of its multi-platform image index.
COPY --from=ghcr.io/astral-sh/uv:0.12.17@sha256:10787c682e4184e4f290de1171fd4703dc63de99221f10fe1c99002ce7fa9acc /uv /bin/uv
WORKDIR /src
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
COPY backend/app ./app
RUN uv build --wheel --out-dir /dist \
 && uv export --locked --no-dev --no-emit-project --format requirements.txt --output-file /dist/requirements.txt

FROM python:3.13-slim-bookworm@sha256:a5a7017efc5969e00ae2b91c8eb0631049a569652aa4ffc4501769049ae45c72
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin parvarish
COPY --from=build /dist /dist
RUN pip install --no-cache-dir --require-hashes -r /dist/requirements.txt \
 && pip install --no-cache-dir --no-deps /dist/*.whl \
 && rm -rf /dist
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER parvarish
# Settings come only from the host's environment; none has a default (SR-24).
CMD ["python", "-m", "app"]
