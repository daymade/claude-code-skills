# Compare MCP discovery in an isolated App Server

Use this probe to measure one MCP server's contribution to its targeted tool
inventory and to the full inventory. Bind the Codex executable and version, and
check the build's `app-server --help` and
[`mcpServerStatus/list` schema](https://github.com/openai/codex/blob/main/codex-rs/app-server-protocol/schema/json/v2/ListMcpServerStatusParams.json).
Confirm `serverName` support before interpreting a targeted request.

1. Prepare a disposable `CODEX_HOME` with the authorized MCP definitions needed
   for the comparison. Use a known working server with an expected tool as the
   positive control. A full listing can start other configured MCP servers, so
   include only servers approved for the probe. Use equivalent starting config,
   working directory, authorization and cache state in both arms. Leave the
   shared App Server and live config alone.
2. Launch the same executable directly over stdio. Change only the value of the
   single launch override between arms. Set `probe_home`, `codex_bin`, and
   `server_name` to the test home, executable, and configured MCP key.

   ```bash
   CODEX_HOME="$probe_home" "$codex_bin" app-server --listen stdio:// \
     -c "mcp_servers.$server_name.enabled=true"
   ```

   For the disabled arm, set that override to `false`. Use a fresh, equivalently
   prepared process for every sample. Do not use the shared daemon or its proxy.
3. Send `initialize` with the test client's `clientInfo`, wait for its response,
   then send `initialized`. Run each request shape in separate fresh processes
   on both arms. Use `detail: "full"` for both, and replace `example` with the
   selected server name.

   ```jsonl
   {"id":2,"method":"mcpServerStatus/list","params":{"detail":"full","serverName":"example"}}
   {"id":2,"method":"mcpServerStatus/list","params":{"detail":"full"}}
   ```

   Match each response by ID. Follow `nextCursor` with the same filters and a
   new request ID until the inventory is complete. Time from sending the first
   list request to receiving the final page. Record repeated samples under each
   request shape and keep startup timing separate. Use a bounded timeout.
4. Check for the expected tool in the selected server's enabled result for both
   request shapes. Check the same server's tools in each disabled result, even
   if a config or status row remains present. A row alone does not demonstrate a
   connection. If the enabled control has no expected tool, or discovery errors,
   times out, or returns incomplete pages, report the comparison as unresolved.
   Compare tool availability and RPC timings separately.
5. Close the test client's input and wait for its App Server to exit. If it
   remains alive, use the launcher's process handle to stop only the owned test
   instance and verify exit. Avoid `thread/start`, `turn/start`, and tool calls.
   Report the measured discovery scope and timing. For a desktop speed claim,
   separately measure the original user action in the actual desktop client.
