FROM python:3.13-slim
WORKDIR /app
# Without --chmod, COPY keeps the file permissions of your computer, and the user below may not be able to read them.
COPY --chmod=755 app/ ./
ARG RELEASE=unknown
ENV RELEASE=$RELEASE PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/health', timeout=2)"]
CMD ["python", "server.py"]
