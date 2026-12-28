FROM python:3.13-slim
WORKDIR /app
COPY app/ ./
# COPY keeps the file permissions of your computer. Make the files readable for every user.
RUN chmod -R a+rX /app
ARG RELEASE=unknown
ENV RELEASE=$RELEASE PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8080/health', timeout=2)"]
CMD ["python", "server.py"]
