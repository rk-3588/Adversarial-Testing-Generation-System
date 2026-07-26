FROM mcr.microsoft.com/powershell:7.5-debian-12 AS powershell
FROM node:22-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 NODE_ENV=production
WORKDIR /app

COPY --from=powershell /opt/microsoft/powershell/7 /opt/microsoft/powershell/7
RUN ln -s /opt/microsoft/powershell/7/pwsh /usr/local/bin/powershell \
    && apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-pip python3-venv ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g promptfoo@0.121.17

COPY web/package*.json ./web/
RUN cd web && npm install
COPY web ./web
RUN cd web && npm run build

COPY api ./api
COPY tools ./tools
COPY prompts ./prompts
COPY problems ./problems
COPY candidates ./candidates
COPY rejects ./rejects
COPY ideas ./ideas
COPY runs ./runs
COPY *.yaml *.ps1 README.md .env.example ./
RUN pip3 install --no-cache-dir --break-system-packages -r api/requirements.txt

EXPOSE 8000
CMD ["uvicorn", "api.app:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
