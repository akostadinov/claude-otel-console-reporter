#!/usr/bin/env python3
"""
Claude Code OTLP Token Collector

This script runs an OTLP gRPC server that receives metrics from Claude Code
and immediately outputs token usage statistics to stdout.

Requirements:
    pip install opentelemetry-api opentelemetry-sdk opentelemetry-proto grpcio

Usage:
    1. Start this script:
       ./otlp_token_collector.py

    2. In another terminal, run Claude Code with telemetry enabled:
       CLAUDE_CODE_ENABLE_TELEMETRY=1   OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317 OTEL_METRICS_EXPORTER=otlp OTEL_EXPORTER_OTLP_PROTOCOL=grpc OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE=cumulative OTEL_METRIC_EXPORT_INTERVAL=10000 claude
"""

import sys
import time
import signal
from datetime import datetime, timedelta
from concurrent import futures
from collections import defaultdict
from typing import Dict, Any, List

import grpc
from opentelemetry.proto.collector.metrics.v1 import metrics_service_pb2
from opentelemetry.proto.collector.metrics.v1 import metrics_service_pb2_grpc
from opentelemetry.proto.common.v1 import common_pb2
from opentelemetry.proto.metrics.v1 import metrics_pb2


class Session:
    """Represents a Claude Code conversation session"""

    def __init__(self, session_id: int):
        self.id = session_id
        self.start_time = datetime.now()
        self.last_update = datetime.now()
        self.tokens = defaultdict(lambda: {
            'input': 0,
            'output': 0,
            'cache_read': 0,
            'cache_write': 0
        })

    def update(self, model: str, token_type: str, value: int):
        """Update token counts for this session"""
        self.last_update = datetime.now()
        self.tokens[model][token_type] = value

    def get_total(self) -> int:
        """Get total tokens across all models"""
        total = 0
        for model_data in self.tokens.values():
            total += sum(model_data.values())
        return total

    def is_stale(self, max_age_minutes: int = 60) -> bool:
        """Check if session hasn't received data in max_age_minutes"""
        age = datetime.now() - self.last_update
        return age > timedelta(minutes=max_age_minutes)

    def get_duration(self) -> str:
        """Get human-readable session duration"""
        duration = self.last_update - self.start_time
        total_seconds = int(duration.total_seconds())
        hours = total_seconds // 3600
        minutes = (total_seconds % 3600) // 60
        seconds = total_seconds % 60

        if hours > 0:
            return f"{hours}h {minutes}m {seconds}s"
        elif minutes > 0:
            return f"{minutes}m {seconds}s"
        else:
            return f"{seconds}s"


class TokenMetricsServicer(metrics_service_pb2_grpc.MetricsServiceServicer):
    """OTLP gRPC service that receives and displays token metrics"""

    def __init__(self):
        self.total_metrics_received = 0
        self.collector_start = datetime.now()
        self.sessions: List[Session] = []
        self.current_session: Session = None

    def Export(self, request, context):
        """Handle incoming OTLP metrics export request"""
        self.total_metrics_received += 1

        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]

        # Parse the metrics from the request
        for resource_metrics in request.resource_metrics:
            # Extract resource attributes (might include session info)
            resource_attrs = self._parse_attributes(resource_metrics.resource.attributes)

            for scope_metrics in resource_metrics.scope_metrics:
                for metric in scope_metrics.metrics:
                    self._process_metric(metric, resource_attrs, timestamp)

        # Return success response
        return metrics_service_pb2.ExportMetricsServiceResponse()

    def _parse_attributes(self, attributes):
        """Parse OTLP attributes into a dictionary"""
        attrs = {}
        for attr in attributes:
            key = attr.key
            value = self._get_attribute_value(attr.value)
            attrs[key] = value
        return attrs

    def _get_attribute_value(self, value):
        """Extract the actual value from an AnyValue"""
        if value.HasField('string_value'):
            return value.string_value
        elif value.HasField('int_value'):
            return value.int_value
        elif value.HasField('double_value'):
            return value.double_value
        elif value.HasField('bool_value'):
            return value.bool_value
        return None

    def _process_metric(self, metric, resource_attrs, timestamp):
        """Process and display a single metric"""
        metric_name = metric.name

        # We're looking for token usage metrics
        if 'token' not in metric_name.lower():
            return

        # Handle different metric types
        if metric.HasField('gauge'):
            for data_point in metric.gauge.data_points:
                self._process_data_point(metric_name, data_point, resource_attrs, timestamp)
        elif metric.HasField('sum'):
            for data_point in metric.sum.data_points:
                self._process_data_point(metric_name, data_point, resource_attrs, timestamp)

    def _get_or_create_session(self, session_id: str) -> Session:
        """Get existing session by ID or create a new one"""
        # Look for existing session
        for session in self.sessions:
            if session.id == session_id:
                return session

        # Create new session
        new_session = Session(session_id)
        self.sessions.append(new_session)
        return new_session

    def _cleanup_stale_sessions(self):
        """Remove sessions that haven't received data in over an hour"""
        self.sessions = [s for s in self.sessions if not s.is_stale()]

    def _process_data_point(self, metric_name, data_point, resource_attrs, timestamp):
        """Process a single data point and output to stdout"""
        # Get the value
        if data_point.HasField('as_int'):
            value = data_point.as_int
        elif data_point.HasField('as_double'):
            value = int(data_point.as_double)
        else:
            return

        # Parse attributes from the data point
        attrs = self._parse_attributes(data_point.attributes)

        # Extract session ID from attributes (try various possible field names)
        session_id = (attrs.get('session.id') or
                     resource_attrs.get('session.id') or
                     'unknown')

        # Extract model name and token type
        model = attrs.get('model', resource_attrs.get('model', 'unknown'))
        token_type = attrs.get('type', 'unknown')

        # Normalize token type
        if 'input' in token_type.lower() or 'input' in metric_name.lower():
            token_type = 'input'
        elif 'output' in token_type.lower() or 'output' in metric_name.lower():
            token_type = 'output'
        elif 'cache_read' in token_type.lower() or 'cache.read' in metric_name.lower():
            token_type = 'cache_read'
        elif 'cache_write' in token_type.lower() or 'cache.write' in metric_name.lower() or 'cache_creation' in metric_name.lower():
            token_type = 'cache_write'
        else:
            return

        # Get or create session and update it
        session = self._get_or_create_session(session_id)
        session.update(model, token_type, value)
        self.current_session = session

        # Cleanup old sessions
        self._cleanup_stale_sessions()

        # Output immediately to stdout
        self._print_current_status(timestamp)

    def _print_current_status(self, timestamp):
        """Print current token usage to stdout"""
        print(f"\n{'='*80}")
        print(f"[{timestamp}] Claude Code Token Usage")
        print(f"{'='*80}")

        if not self.current_tokens:
            print("No token metrics received yet...")
            print(f"{'='*80}\n")
            sys.stdout.flush()
            return

        total_input = 0
        total_output = 0
        total_cache_read = 0
        total_cache_write = 0

        for model in sorted(self.current_tokens.keys()):
            data = self.current_tokens[model]

            print(f"\nModel: {model}")
            print(f"  Input tokens:        {data['input']:>12,}")
            print(f"  Output tokens:       {data['output']:>12,}")
            print(f"  Cache read tokens:   {data['cache_read']:>12,}")
            print(f"  Cache write tokens:  {data['cache_write']:>12,}")

            subtotal = data['input'] + data['output'] + data['cache_read'] + data['cache_write']
            print(f"  Subtotal:            {subtotal:>12,}")

            total_input += data['input']
            total_output += data['output']
            total_cache_read += data['cache_read']
            total_cache_write += data['cache_write']

        grand_total = total_input + total_output + total_cache_read + total_cache_write

        print(f"\n{' TOTAL ':-^80}")
        print(f"  Total input:         {total_input:>12,}")
        print(f"  Total output:        {total_output:>12,}")
        print(f"  Total cache read:    {total_cache_read:>12,}")
        print(f"  Total cache write:   {total_cache_write:>12,}")
        print(f"  {'─'*40}")
        print(f"  GRAND TOTAL:         {grand_total:>12,}")

        # Calculate context utilization if we know the limit
        # Claude typically has 200k token context window
        context_limit = 200000
        utilization_pct = (grand_total / context_limit) * 100 if grand_total > 0 else 0

        print(f"\n  Context utilization: {utilization_pct:>11.2f}% of {context_limit:,} tokens")

        # Show a visual bar
        bar_length = 50
        filled = int(bar_length * utilization_pct / 100)
        bar = '█' * filled + '░' * (bar_length - filled)
        print(f"  [{bar}]")

        print(f"{'='*80}\n")
        sys.stdout.flush()


def serve():
    """Start the OTLP gRPC server"""
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    servicer = TokenMetricsServicer()

    metrics_service_pb2_grpc.add_MetricsServiceServicer_to_server(
        servicer, server
    )

    # Listen on the default OTLP gRPC port
    port = 4317
    server.add_insecure_port(f'[::]:{port}')
    server.start()

    print("="*80)
    print("Claude Code OTLP Token Collector")
    print("="*80)
    print(f"Listening on port {port}")
    print("\nTo enable metrics in Claude Code, run:")
    print(f"  CLAUDE_CODE_ENABLE_TELEMETRY=1 \\")
    print(f"  OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:{port} \\")
    print(f"  claude")
    print("\nWaiting for metrics... (Press Ctrl+C to stop)")
    print("="*80)
    sys.stdout.flush()

    # Handle graceful shutdown
    def signal_handler(sig, frame):
        print("\n\nShutting down OTLP collector...")
        servicer._print_current_status(datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3])
        print("Stopped.")
        server.stop(0)
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        server.stop(0)


if __name__ == '__main__':
    serve()
