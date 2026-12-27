# Context Window Configuration

Deep technical detail for the `[1m]` context-window marker and the reusable
"did this env var actually change the outgoing request" recipe. The SKILL.md
keeps only the decision rule (what to set per provider) and points here for the
mechanism — because the rule is needed at template-writing time, while the
mechanism is reference knowledge you reach for when something looks wrong.

## The `[1m]` marker — full mechanism

When `ANTHROPIC_MODEL` (or `ANTHROPIC_DEFAULT_HAIKU_MODEL` / `ANTHROPIC_DEFAULT_SONNET_MODEL` / `ANTHROPIC_DEFAULT_OPUS_MODEL` / `CLAUDE_CODE_SUBAGENT_MODEL`) ends in the literal four characters `[1m]`, Claude Code's own CLI — not the upstream provider — parses that suffix before sending a request:

1. Strips `[1m]` off the `model` field, so the upstream provider receives the clean ID (for example `custom-model` for a configured `custom-model[1m]`).
2. Adds `context-1m-2025-08-07` to the outgoing `anthropic-beta` header.

Use the loopback capture below to compare the model field, context header and
reported client window for the selected client version. Other headers can vary
between invocations. The suffix configures the client's budget. Verify actual
provider capacity separately against the model's public documentation or a
controlled request to the intended endpoint.

## Verify the marker on each non-interactive invocation

Keep `[1m]` to select the 1M client budget when the `claude --bare -p`
readback confirms that budget. Capture the exact command before applying this result to
another print-mode or SDK entry point. Use the provider's bare model ID for a
direct API caller that does not perform Claude Code's normalization.

In the loopback probe, compare the configured model, transmitted model ID,
context beta header and reported client window. Run a bare-model control
against the same server. To test a client-side refusal, use a larger
synthetic input after the server has accepted a control request. Compare
any context-limit override one at a time. Record the diagnostic and process
result alongside the captured request.

Run the capture recipe below to reproduce model normalization and the reported
client window with an isolated configuration.

## Check the model and window together

Before updating a template, verify the current model ID and supported context
limit in the provider's public documentation. Compare both the client limit
and the compaction window with that limit. A hypothetical 16K model with a
1M client budget demonstrates the mismatch.

## Verifying an env var actually changes the outgoing request

Capture the request directly to check whether a Claude Code setting or flag
changes what the server receives. Read the outgoing fields independently of
template comments and client debug output.

Run this from a shell with Python 3.10+ and `claude` on PATH. It binds an unused
loopback port before launching the client, uses dummy authentication and an empty
configuration directory, disables tools and external MCP configuration, and
removes its temporary configuration when finished. It does not call a real model
provider. The mock response measures client request construction, not a provider's
capacity or real token usage.

```bash
python3 -B - <<'PY'
import http.server
import json
import os
import subprocess
import tempfile
import threading

captured = []

class Capture(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        captured.append({"model": body.get("model"),
                         "beta": self.headers.get("anthropic-beta")})
        response = json.dumps({
            "id": "msg_probe", "type": "message", "role": "assistant",
            "model": body.get("model"),
            "content": [{"type": "text", "text": "OK"}],
            "stop_reason": "end_turn",
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)

    def log_message(self, *args):
        pass

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Capture)
worker = threading.Thread(target=server.serve_forever, daemon=True)
worker.start()
try:
    for model in ("custom-model[1m]", "custom-model"):
        with tempfile.TemporaryDirectory(prefix="context-probe-") as config:
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith(("ANTHROPIC_", "CLAUDE_", "CLAUDECODE"))}
            env.update(CLAUDE_CONFIG_DIR=config, ANTHROPIC_API_KEY="dummy",
                       ANTHROPIC_BASE_URL=f"http://127.0.0.1:{server.server_port}",
                       NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
            first = len(captured)
            result = subprocess.run([
                "claude", "--bare", "-p", "hi", "--model", model, "--tools", "",
                "--disable-slash-commands", "--setting-sources", "",
                "--strict-mcp-config", "--output-format", "json",
                "--no-session-persistence",
            ], env=env, cwd=config, capture_output=True, text=True, timeout=30)
            result.check_returncode()
            output = json.loads(result.stdout)
            print(json.dumps({"configured": model, "exit": result.returncode,
                              "requests": captured[first:],
                              "modelUsage": output.get("modelUsage"),
                              "result": output.get("result"), "stderr": result.stderr}))
            if output.get("is_error"):
                raise RuntimeError(output)
            if len(captured) == first:
                raise RuntimeError("No model request reached the capture server")
finally:
    server.shutdown()
    worker.join()
    server.server_close()
PY
```

Keep the command array explicit when adapting this recipe to another invocation.
Change one flag or environment variable at a time, and compare the captured
request, exit status and result's `modelUsage` together. Use a large input when
checking rejection thresholds; the `hi` prompt only tests request construction.
A zero-request failure is evidence of client-side rejection only after the same
server has accepted a control request successfully.

When a profile launcher emits diagnostics alongside native JSON, do not pass its
entire stdout to `json.loads`. Use the existing
[native-command capture entry](../SKILL.md#callers-that-capture-native-structured-output)
to attach capture at the native invocation and preserve the launcher's existing
behavior. Save the original stdout/stderr as private task evidence so a parser
fix can reread those bytes without repeating the model call.
