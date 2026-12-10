FROM debian:bookworm-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1

# gatttool 在 bookworm 的 bluez-test-tools 里（bluez-deprecated-tools 已不存在）
RUN apt-get update -qq \
 && apt-get install -y -qq --no-install-recommends \
      bluez bluez-test-tools python3 ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 只拷需要的代码，不带 docs/ 和 参考资料/
COPY src/protocol.py /app/src/protocol.py
COPY src/daemon.py   /app/src/daemon.py
COPY web/remote.html /app/web/remote.html
COPY web/protocol.js /app/web/protocol.js

# 证书和 token 放卷里，容器重建不丢
VOLUME ["/config"]

EXPOSE 8443

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python3 -c "import ssl,socket,urllib.request; \
c=ssl._create_unverified_context(); \
urllib.request.urlopen('https://127.0.0.1:8443/api/health',context=c,timeout=4)" || exit 1

ENTRYPOINT ["python3", "/app/src/daemon.py", "--host", "::", "--port", "8443", \
            "--cert", "/config/cert.pem", "--key", "/config/key.pem"]
