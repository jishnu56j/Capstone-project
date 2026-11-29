FROM alpine:3.24 AS runtime
RUN apk upgrade --no-cache && apk add --no-cache python3

FROM runtime AS build
ARG SOURCE_DATE_EPOCH=0
WORKDIR /build
COPY service.py .
RUN python3 -m compileall -b service.py && touch -d "@$SOURCE_DATE_EPOCH" service.pyc

FROM runtime
ARG REVISION=local
LABEL org.opencontainers.image.revision=$REVISION
ENV REVISION=$REVISION PYTHONUNBUFFERED=1
WORKDIR /app
COPY --from=build /build/service.pyc .
USER 1001:1001
EXPOSE 8080
CMD ["python3", "service.pyc"]
