# Claude Code OTLP Token Collector

A lightweight OTLP collector that listens for token usage metrics from Claude Code and displays them in real-time on stdout.

## Features

- Listens on port 4317 (standard OTLP gRPC port)
- Displays token usage immediately when metrics are received
- Shows context utilization percentage and visual progress bar
- Tracks input, output, cache read, and cache write tokens per model
- Calculates total context usage across all models

## Installation

```bash
# Install dependencies
pip install -r requirements-otlp.txt

# Make the script executable
chmod +x otlp_token_collector.py
```

## Usage

### Step 1: Start the collector

In one terminal, run:

```bash
./otlp_token_collector.py
```

You should see:
```
================================================================================
Claude Code OTLP Token Collector
================================================================================
Listening on port 4317

To enable metrics in Claude Code, run:
  CLAUDE_CODE_ENABLE_TELEMETRY=1 \
  OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4317 \
  OTEL_METRICS_EXPORTER=otlp \
  OTEL_EXPORTER_OTLP_PROTOCOL=grpc \
  OTEL_METRIC_EXPORT_INTERVAL=10000 \
  OTEL_EXPORTER_OTLP_METRICS_TEMPORALITY_PREFERENCE=cumulative \
  claude

Waiting for metrics... (Press Ctrl+C to stop)
================================================================================
```

### Step 2: Run Claude Code with telemetry enabled

In another terminal as described above.

### Step 3: Watch the metrics

As you use Claude Code, the collector will immediately output token usage updates to stdout:

```
================================================================================
[2025-10-20 14:32:15.123] Claude Code Token Usage
================================================================================

Model: claude-sonnet
  Input tokens:               1,234
  Output tokens:              5,678
  Cache read tokens:         98,765
  Cache write tokens:        12,345
  Subtotal:                 118,022

─────────────────────────────────── TOTAL ────────────────────────────────────
  Total input:                1,234
  Total output:               5,678
  Total cache read:          98,765
  Total cache write:         12,345
  ────────────────────────────────────────
  GRAND TOTAL:              118,022

  Context utilization:       59.01% of 200,000 tokens
  [█████████████████████████████░░░░░░░░░░░░░░░░░░░░░]
================================================================================
```

## How It Works

1. The script starts a gRPC server implementing the OTLP Metrics Service protocol
2. Claude Code sends token usage metrics to this server
3. The script parses incoming metrics and maintains running totals
4. Each time new metrics arrive, it immediately prints the current status to stdout
5. Context utilization is calculated against Claude's 200k token limit

## Limitations
The catch is that this doesn't correctly represent Caude's context, I believe because OTEL metrics are incomplete. See https://github.com/anthropics/claude-code/issues/1186 for more details and you can state your support for the issue.

You can use the presently undocumented `/context` claude command.

## Troubleshooting

### Port already in use
If port 4317 is already in use, you can modify the `port` variable in the script and update the `OTEL_EXPORTER_OTLP_ENDPOINT` accordingly.

### No metrics received
- Ensure all necessary variables have been set when running Claude Code
- Verify the endpoint URL matches where the collector is listening
- Check that no firewall is blocking port 4317
- You can run `claude` with the `--debug` option and set collector to `console` to see whether metrics are reported in the debug log `~/cloude/debug/latest`

### Dependencies installation fails
Make sure you're using Python 3.8 or later:
```bash
python3 --version
```

## Notes

- The collector assumes a 200k token context limit (adjust in code if needed)
- Metrics are cumulative for the session
- Press Ctrl+C to stop the collector and see final statistics
