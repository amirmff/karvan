FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY libs/karvan_common /app/karvan_common
COPY services/product-service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY services/product-service/product_service /app/product_service

RUN useradd --system --uid 10001 --create-home karvan
USER 10001

EXPOSE 8002
CMD ["uvicorn", "product_service.main:app", "--host", "0.0.0.0", "--port", "8002"]
