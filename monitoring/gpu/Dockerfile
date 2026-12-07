FROM nvidia/cuda:12.4.1-base-ubuntu22.04

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY nvidia_smi_exporter.py .
EXPOSE 9400
CMD ["python3", "/app/nvidia_smi_exporter.py"]
