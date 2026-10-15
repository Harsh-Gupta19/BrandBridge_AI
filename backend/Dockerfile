FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY backend/alembic.ini .
COPY backend/alembic ./alembic
COPY tools/__init__.py ./tools/__init__.py
COPY tools/annotation_facility ./tools/annotation_facility

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

COPY tools/caption_classifier ./tools/caption_classifier
COPY tools/dataset_preparation ./tools/dataset_preparation
