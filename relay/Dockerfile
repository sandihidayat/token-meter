FROM python:3.12-alpine
WORKDIR /app
COPY server.py .
RUN adduser -D -u 10001 relay && mkdir -p /data && chown relay:relay /data
USER relay
ENV TOKEN_METER_DIR=/data TOKEN_METER_HOST=0.0.0.0 TOKEN_METER_PORT=8791
EXPOSE 8791
CMD ["python3", "server.py", "serve"]
