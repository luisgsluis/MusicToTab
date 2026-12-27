FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app
COPY controller_core.py server.py /app/
RUN python -m py_compile controller_core.py server.py

EXPOSE 8080
CMD ["python", "server.py"]
