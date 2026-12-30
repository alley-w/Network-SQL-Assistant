FROM node:24-bookworm-slim AS node
FROM python:3.12-slim-bookworm
COPY --from=node /usr/local/bin/node /usr/local/bin/node
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 unixodbc tdsodbc && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY .streamlit/ ./.streamlit/
COPY network_sql/ ./network_sql/
COPY querylens/ ./querylens/
COPY tests/ ./tests/
COPY tools/ ./tools/
COPY benchmarks/ ./benchmarks/
COPY app.py ui.py generate.py evaluate.py evaluate_model.py exercises.sql ./
CMD ["python", "app.py"]
