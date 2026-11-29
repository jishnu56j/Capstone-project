FROM alpine:3.24 AS runtime
RUN apk upgrade --no-cache && apk add --no-cache python3

FROM runtime AS build
ARG SOURCE_DATE_EPOCH=0
WORKDIR /build
COPY db.py server.py ./
RUN python3 -m compileall -b db.py server.py && \
    touch -d "@$SOURCE_DATE_EPOCH" db.pyc server.pyc

FROM runtime
ARG REVISION=local
LABEL org.opencontainers.image.revision=$REVISION
ENV REVISION=$REVISION PYTHONUNBUFFERED=1 PORT=8081 DB_PATH=/data/backend.db
WORKDIR /app
RUN mkdir -p /data && chown 1001:1001 /data
COPY --from=build /build/db.pyc /build/server.pyc ./
USER 1001:1001
EXPOSE 8081
CMD ["python3", "server.pyc"]
