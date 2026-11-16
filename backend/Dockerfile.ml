# ML runner: the backend dependencies plus sentence-transformers (CPU PyTorch), for the
# scripts that embed creators. Not the API image (Dockerfile): that one must stay small.
#
#   docker compose --profile ml build ml
#   docker compose --profile ml run --rm ml python scripts/build_representations.py --limit 20
#
# The repository is mounted at /work at run time (see docker-compose.yml), so code changes
# need no rebuild; only dependency changes do. The Hugging Face cache is a named volume, so
# the model is downloaded once.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV HF_HOME=/hf-cache

WORKDIR /work

# Large wheels (PyTorch, scipy): give pip more time and retries than its defaults.
ENV PIP_DEFAULT_TIMEOUT=180
ENV PIP_RETRIES=8

# Three layers, biggest and most stable first, so a change to requirements-ml.txt does not
# re-download PyTorch.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch
COPY requirements-ml.txt ./
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu \
       -r requirements-ml.txt

CMD ["python", "-c", "print('ML runner ready; run a script, e.g. scripts/build_representations.py')"]
