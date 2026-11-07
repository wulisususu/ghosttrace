# ADR-0009: OTLP/HTTP ingestion

- Status: accepted (2026-11-07)

Services export OTLP/HTTP (protobuf or JSON) either directly or via an
OpenTelemetry Collector (`otlphttp` exporter) to
`POST /api/v1/otlp/v1/traces`. GhostTrace parses with `opentelemetry-proto`,
maps spans/exception events to its internal event contract (not claiming the
internal keys are official OTel attributes), redacts, and stores them as
`events` rows with `source_type=live_execution`.
