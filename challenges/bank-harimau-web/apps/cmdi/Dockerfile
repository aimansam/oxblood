FROM golang:1.22-alpine AS builder

WORKDIR /build
COPY go.mod .
COPY main.go .
COPY templates/ templates/

RUN CGO_ENABLED=0 go build -o netcheck .

FROM alpine:3.19

RUN apk add --no-cache bind-tools iputils bash docker-cli

WORKDIR /app
COPY --from=builder /build/netcheck .
COPY entrypoint.sh .
RUN chmod +x entrypoint.sh

EXPOSE 8080

HEALTHCHECK --interval=3s --timeout=2s --retries=3 CMD wget -qO- http://localhost:8080/ || exit 1

ENTRYPOINT ["./entrypoint.sh"]
