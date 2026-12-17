FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        cups \
        cups-client \
        cups-ipp-utils \
        cups-filters \
        curl \
        nmap \
        net-tools \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml /app/pyproject.toml
RUN pip install --upgrade pip \
    && python -c "import subprocess, sys, tomllib; deps = tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']; subprocess.check_call([sys.executable, '-m', 'pip', 'install', *deps])"

COPY . /app
RUN chmod +x /app/docker/entrypoint.sh

ARG WEBPRINTER_VERSION=dev
ENV WEBPRINTER_VERSION=${WEBPRINTER_VERSION}

EXPOSE 8000

ENTRYPOINT ["/app/docker/entrypoint.sh"]
