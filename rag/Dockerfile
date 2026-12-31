FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app
COPY rag/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY rag/__init__.py ./rag/__init__.py
COPY rag/app ./rag/app
COPY rag/mcp_server.py ./rag/mcp_server.py
EXPOSE 8090
CMD ["uvicorn", "rag.app.main:app", "--host", "0.0.0.0", "--port", "8090"]
