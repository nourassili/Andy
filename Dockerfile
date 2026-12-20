FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY pyproject.toml config.toml ./
COPY andy ./andy

# Editable install keeps config.toml beside the package. project_root() is that directory.
RUN pip install --no-cache-dir -e .

ENV SMS_PORT=8080 \
    DATABASE_PATH=/data/andy.db \
    PYTHONDONTWRITEBYTECODE=1

EXPOSE 8080

CMD ["python", "-m", "andy.sms"]
