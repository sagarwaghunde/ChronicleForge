# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""OpenTelemetry distributed tracing setup (Cloud Trace in GCP, local fallback)."""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
)

from app.config import load_config

_TRACING_CONFIGURED = False


def configure_tracing(
    *,
    service_name: str = "chronicleforge",
    exporter: SpanExporter | None = None,
    force: bool = False,
) -> TracerProvider:
    """Initializes the OpenTelemetry TracerProvider for end-to-end agent tracing."""
    global _TRACING_CONFIGURED
    if _TRACING_CONFIGURED and not force:
        current = trace.get_tracer_provider()
        if isinstance(current, TracerProvider):
            return current

    cfg = load_config()
    resource = Resource.create({"service.name": service_name})
    provider = TracerProvider(resource=resource)

    if exporter is not None:
        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif cfg.enable_otel_cloud_trace and cfg.gcp_project:
        try:
            from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

            provider.add_span_processor(
                BatchSpanProcessor(CloudTraceSpanExporter(project_id=cfg.gcp_project))
            )
        except Exception:
            # Leave provider active with in-process spans if Cloud Trace is unavailable.
            pass

    trace.set_tracer_provider(provider)
    _TRACING_CONFIGURED = True
    return provider


def get_tracer(name: str = "chronicleforge") -> trace.Tracer:
    """Returns an OpenTelemetry tracer for ChronicleForge spans."""
    if not _TRACING_CONFIGURED:
        configure_tracing()
    return trace.get_tracer(name)
