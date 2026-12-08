FROM pytorch/pytorch:2.4.1-cuda12.1-cudnn9-runtime
WORKDIR /app
ARG BASELINE_REQUIREMENTS=requirements.txt
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt requirements-vision.txt ./
RUN pip install --no-cache-dir -r "${BASELINE_REQUIREMENTS}" \
    && if [ "${BASELINE_REQUIREMENTS}" = "requirements.txt" ]; then \
        pip uninstall -y torchvision; \
    fi
COPY server.py multimodal.py ./
EXPOSE 8000
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8000"]

