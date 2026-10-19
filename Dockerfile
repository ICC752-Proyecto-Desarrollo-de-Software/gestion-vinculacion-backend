FROM python:3.14-slim-trixie

# Copiamos el binario de uv desde su imagen oficial (versión fijada).
COPY --from=ghcr.io/astral-sh/uv:0.13.1 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    UV_PYTHON_DOWNLOADS=0

WORKDIR /app

# 1) Instalar SOLO las dependencias (capa cacheable mientras no cambie uv.lock).
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project

# 2) Copiar el código del proyecto y sincronizar.
COPY . /app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked

# Ponemos el entorno virtual primero en el PATH.
ENV PATH="/app/.venv/bin:$PATH"

# Puerto por defecto; se sobrescribe con PROJECT_PORT en runtime (env_file / -e).
ENV PROJECT_PORT=8000
EXPOSE ${PROJECT_PORT}

# Forma shell para expandir PROJECT_PORT; exec deja a fastapi como PID 1 (recibe SIGTERM).
CMD ["sh", "-c", "exec fastapi run app/main.py --host 0.0.0.0 --port ${PROJECT_PORT}"]
