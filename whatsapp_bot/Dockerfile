FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir gunicorn==23.0.0 && useradd --uid 10001 --create-home bot && mkdir /data && chown bot:bot /data
COPY bot.py /app/bot.py
ENV PYTHONUNBUFFERED=1 BOT_DB_PATH=/data/motored.sqlite3
USER bot
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/healthz', timeout=3)"
CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--workers", "1", "--threads", "4", "--timeout", "90", "bot:create_app()"]
