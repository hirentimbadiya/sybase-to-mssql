FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl gnupg ca-certificates apt-transport-https \
    unixodbc unixodbc-dev \
    freetds-dev freetds-bin tdsodbc \
  && rm -rf /var/lib/apt/lists/*

# Microsoft ODBC Driver 18 for SQL Server (inside linux/amd64 container)
RUN set -eux; \
  curl -fsSL https://packages.microsoft.com/keys/microsoft.asc | gpg --dearmor -o /usr/share/keyrings/microsoft-prod.gpg; \
  echo "deb [arch=amd64 signed-by=/usr/share/keyrings/microsoft-prod.gpg] https://packages.microsoft.com/debian/12/prod bookworm main" \
    > /etc/apt/sources.list.d/microsoft-prod.list; \
  apt-get update; \
  ACCEPT_EULA=Y apt-get install -y --no-install-recommends msodbcsql18; \
  rm -rf /var/lib/apt/lists/*

# Register FreeTDS driver for Sybase (pyodbc)
# Register FreeTDS + Microsoft ODBC 18 drivers
RUN set -eux; \
  FREETDS_DRIVER="$(ls /usr/lib/*/odbc/libtdsodbc.so | head -n 1)"; \
  FREETDS_SETUP="$(ls /usr/lib/*/odbc/libtdsS.so   | head -n 1)"; \
  MSODBC_DRIVER="$(ls /opt/microsoft/msodbcsql18/lib64/libmsodbcsql-18*.so* | head -n 1)"; \
  printf "%s\n" \
    "[FreeTDS]" \
    "Description=FreeTDS Driver" \
    "Driver=${FREETDS_DRIVER}" \
    "Setup=${FREETDS_SETUP}" \
    "UsageCount=1" \
    "" \
    "[ODBC Driver 18 for SQL Server]" \
    "Description=Microsoft ODBC Driver 18 for SQL Server" \
    "Driver=${MSODBC_DRIVER}" \
    "UsageCount=1" \
    > /etc/odbcinst.ini; \
  odbcinst -q -d


WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
EXPOSE 8000
