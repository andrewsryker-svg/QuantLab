FROM python:3.12-slim AS assets
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates libdigest-sha-perl && rm -rf /var/lib/apt/lists/*
COPY web/ /build/web/
COPY python-research/dashboard.html python-research/quantitative.css python-research/quantitative.mjs /build/python-research/
RUN sh /build/web/build.sh /build/dist

FROM python:3.12-slim AS engine
RUN apt-get update && apt-get install -y --no-install-recommends cmake g++ make && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY CMakeLists.txt ./
COPY cpp-engine/ ./cpp-engine/
RUN cmake -S . -B /build -DCMAKE_BUILD_TYPE=Release && cmake --build /build --parallel 2 && ctest --test-dir /build --output-on-failure

FROM python:3.12-slim
ENV PYTHONPATH=/opt/quantlab/python-research PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PGSSLMODE=require \
    QUANTLAB_ENGINE=/opt/quantlab/bin/quantlab OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /opt/quantlab
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates tzdata libstdc++6 libgcc-s1 && rm -rf /var/lib/apt/lists/*
COPY requirements-api.txt requirements-postgres.txt requirements-optimization.txt ./
RUN pip install --no-cache-dir -r requirements-api.txt -r requirements-postgres.txt -r requirements-optimization.txt
COPY python-research/*.py ./python-research/
COPY python-research/intelligence/ ./python-research/intelligence/
COPY --from=assets /build/dist/ ./web/
COPY --from=engine /build/quantlab ./bin/quantlab
ARG QUANTLAB_FETCH_FRENCH_DATA=0
RUN if [ "$QUANTLAB_FETCH_FRENCH_DATA" = 1 ]; then \
      python python-research/fetch_french_25_portfolios.py && python python-research/fetch_french_five_factors.py; \
    fi
USER 10001
CMD ["sh", "-c", "exec python -m uvicorn intelligence.pilot:create_app --factory --host 0.0.0.0 --port ${PORT:-10000} --no-proxy-headers --no-access-log --limit-concurrency 24"]
