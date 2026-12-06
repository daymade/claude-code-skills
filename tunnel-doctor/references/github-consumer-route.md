# GitHub consumer-route recovery

## Read the failing consumer

Keep the failed command, stage and repository or ref. Test the same consumer that failed. A browser that opens GitHub proves browser reachability; it gives no CLI or write receipt. For websites with an already authenticated browser session, first check the current site, identity and page state. If only the local action failed, read the fresh page and resume from the observed state.

- `gh` fails during visibility, permissions, PR or Actions reads. Run the API probe with the route listed for `api.github.com` in the local site-access matrix.
- `git` reports SSH banner exchange or data-path errors. Run the Git probe on the repository's configured remote and the exact ref. Keep the installed SSH retry wrapper's limit. An SSH failure and an HTTPS API failure each need their own observation.
- GitHub returns authorization, scope, rate-limit or missing-object signals. Use the GitHub operation's identity and readback procedures before changing routes.

```sh
python3 tunnel-doctor/scripts/github_route_probe.py api OWNER/REPO --proxy "$GITHUB_API_PROXY"
python3 tunnel-doctor/scripts/github_route_probe.py --timeout 35 git refs/heads/main --cwd "$TASK_REPO"
```

Pass `--proxy` only when a real route is recorded. Omit it to observe the inherited CLI route. The probe prints the completed repository or ref response on success and classifies a failed consumer. It has no writes or proxy changes.

## Resume from the last confirmed state

1. If Git had a write in flight, read its exact target ref first. Matching the intended SHA settles that step, including a failure after the remote accepted it.
2. If the read only matches a corrected route, set the route on the affected process. Git uses its [existing SSH bounded retry and HTTPS fallback](proxy_conflict_reference.md); keep repository remotes and system proxy settings intact for this recovery. For authenticated short API requests, a bounded retry on the recorded route can handle transient resets. Use the existing route-specific recovery for confirmed recurring probe failures.
3. Repeat only the authorized unfinished command. Resolve API or Git checks whose state is still unknown through their owner before claiming merge or publication.
4. Finish by reading the requested output from the original consumer. If it is still unreachable, leave the outstanding command and the specific failed check. Keep other business handoffs moving if they have their own verification path.

No local network changes are needed for a modal/window state error, stale AX IDs, a version conflict, or an app approval denial. Resume UI work from the current displayed state or the app's documented recovery.
