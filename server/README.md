# BeanKit server

The phone and watch connect to BeanKit over HTTPS. BeanKit maintains a native HA
WebSocket connection, owns accepted commands, and sends notifications directly to
Apple. FlightSync publishes data to BeanKit; neither app connects to FlightSync.
There is no custom HA integration in the deployable source tree.

## Runtime

Run one Python 3.13 process with `server/requirements.txt`, or use the supplied
Dockerfile and resource-limited Compose definition. Image building, deployment,
and app releases require separate authorization. The Dockerfile copies only
`server/`; historical integration fixtures are never shipped.

The service entrypoint is
`uvicorn server.beankit.app:configured_app --factory --port 3000 --no-access-log`.
Set `BEANKIT_CONFIG_FILE` to a private JSON configuration. Terminate public HTTPS
at the existing reverse proxy; forward only the BeanKit API. HA can remain on a
private network. Configure a HA access token authorized for the required entities
and service calls. The applications never receive this token.

Use `python -m server.beankit.provision --private-dir /private init
--public-url https://beankit.example.com --ha-url http://homeassistant:8123`
to prepare configuration offline. It writes a single-use phone setup credential
to `/private/owner-setup` without printing it. Put the HA token in the configured
private `ha-token` file. Match paths to the runtime/container mount; the Compose
example mounts `/etc/beankit` as `/private`. Files must be readable/writable by
UID 10001 and inaccessible to unrelated users. Use `config.example.json` as the
configuration reference, not as a populated credential file.

The Apple key is `/private/fancontrol-apns.p8`. Set APNs `enabled`, `team_id`, and
`key_id` in private configuration. The existing phone/watch topics are unchanged.
Keep the key, SQLite database/WAL files, HA token, and service tokens outside Git,
images, source archives, and diagnostics. The process locks its database to prevent
multiple workers from dispatching the same operation. Do not run multiple replicas.

The owner phone enters the BeanKit HTTPS URL and setup credential, then uses
Keychain-held owner credentials. For recovery after a lost setup response or phone
replacement, stop BeanKit and use an explicitly authorized owner credential reset;
do not erase the device/operation database or reuse old device credentials.

## App and owner API

All endpoints are under `/v1`; all POST requests use JSON and bounded bodies.
Responses are never cached. `GET /health` reports process/HA connectivity only.

| Endpoint | Authentication / purpose |
| --- | --- |
| `/owner/setup` | Single-use setup credential; issues the owner phone credential |
| `/pair/create`, `/pair/poll`, `/pair/acknowledge` | Existing RSA pairing envelope and temporary polling token; Apple watches only |
| `/owner/pair_lookup`, `/owner/pair_approve` | Owner Bearer credential; compare the fingerprint shown on the watch |
| `/owner/watches`, `/owner/catalog`, `/owner/configuration`, `/owner/configure` | Owner administration, entity discovery, and revision-checked panel configuration |
| `/owner/link`, `/owner/revoke` | Link the observation-only phone credential, or revoke the watch and companion |
| `/owner/operation_submit`, `/owner/operation_status`, `/owner/operation_cancel` | Owner-authenticated phone command access using the shared operation engine |
| `/watch/request` | Existing authenticated encrypted packets; configuration, observations, operations, push registration/receipts, flight snapshots |

Watch command requests retain their existing absolute command, UUID, original issue
time, and captured entity/panel roles. The background continuation uses the same
operation and a fresh nonce. BeanKit persists ownership before replying or
dispatching. Gray means handoff pending; teal means authenticated BeanKit ownership,
not physical completion. No extra watch command status UI is added.

BeanKit keeps the 180-second execution deadline and 15-second read-only grace.
Cancellation, supersession, approved roles, one-second fan debounce, and bounded
shared wakes survive recovery. One-shot dispatch boundaries are stored before HA
calls; ambiguous actions are never replayed. HA service acknowledgment is distinct
from a fresh matching observation. Scripts/scenes acknowledge dispatch only.
Terminal failures/unconfirmed outcomes use the dedicated watch APNs registration.
Normal delays are silent, and failures are suppressed after cancellation/revocation
or a newer conflicting intent. Existing local watch handoff fallback remains.

HA reconnects resubscribe and refresh the state cache. During accepted work only,
coalesced read-only snapshots refresh HA report timestamps at most every five
seconds. Passive synchronization does not wake vehicles. The protocol uses HA's
[native WebSocket API](https://contributors.home-assistant.io/core/internals/websocket-api/)
and preserves [state report freshness](https://contributors.home-assistant.io/blog/2024/03/20/state_reported_timestamp/).

## Service API

Use `provision ... service NAME --watch-id ID --capability notifications` (repeat
flags as needed) to issue a private service token. Supported capabilities are
`notifications`, `data:flights`, and `selection`. Transfer the token only to the
corresponding service; restart BeanKit after private configuration changes.
Service keys never authorize physical commands or owner administration.

Publish with a Bearer service credential, `watch_id`, a producer-unique `event_id`,
and optional `ttl_seconds` (default 300, maximum 43200). The same event ID and exact
payload return its existing result; changed payloads return 409. Dedupe records
are bounded to 4096 and retained until 24 hours after expiry. A full queue returns
503 so producers retain their pending deliveries.

- `POST /v1/services/notifications`: `title`, `message`, and `destination` (`phone`
  by default, or `watch`). Durable queue acceptance returns 202 with an ID/status.
  Definitive transient APNs rejections retry before expiry; a lost APNs response
  remains unconfirmed and is not blindly replayed. APNs acceptance is not receipt.
- `POST /v1/services/data`: `type: "flights"`, `version: 1`, positive increasing
  `revision`, and `payload` using the existing FlightSync snapshot format. Data
  and its acceptance record commit together. Superseded revisions return 409.
  Stored snapshots are readable by both apps; expired data is marked unavailable.
- `POST /v1/services/selection`: `active` is an already approved entity or
  `panel.ID`. Changes opening selection once, without physical commands. This
  replaces HA's old BeanKit selection services.

Notifications are hints; apps fetch current authenticated data on receipt/opening.
Existing flight/crew/gate views and phone messages remain; there is no generic data
viewer. Phone messages still expire locally after 12 hours and remain dismissible
offline. Delivery queues are operational state, not a new message-history API.

## Coordinated migration

This source migration is not deployed. The new service API and updated iPhone/watch
apps must be installed together. Existing Apple identifiers/topics remain, but a
one-time re-pair is required. Old apps do not speak this server API.

1. Prepare BeanKit's private config, storage, TLS route, HA access, and APNs key.
   Do not change the running HA sender yet.
2. Deploy the prepared service and coordinated app release when authorized. Set
   up the owner phone, pair the watch, and recreate approved panels in phone
   settings. On Duty uses BeanKit flight data and needs no HA flight sensors.
3. Configure FlightSync's `FLIGHTSYNC_BEANKIT_CONFIG_FILE` with BeanKit URL,
   private service `token_file`, and approved `watch_ids`. Its startup publisher
   seeds the current canonical snapshot and retries its SQLite outbox. The old
   authenticated snapshot endpoint remains available for server-side inspection;
   direct phone registrations return 410 in BeanKit mode. Direct FlightSync APNs
   delivery is disabled in that mode.
4. Inventory existing `fan_control.send_notification`, `set_active_device`, and
   `set_active_panel` automation references. Replace them with authenticated HA
   REST commands to the corresponding BeanKit service endpoints. Keep service
   tokens in HA's private secrets configuration, never automation source examples.
5. Drain old accepted HA operations, disable old notification senders, switch the
   existing signing-key ownership to BeanKit, then unload/remove the HA integration.
   Keep unrelated integrations, pairings, private user data, and permanent key
   copies intact. Never send a physical command as a migration check without
   explicit authorization.

Historical integration and relay tests are preserved. The retired integration
exists only under `tests/fixtures/legacy_ha` for regression comparisons; it is not
an installable component of the new product. Prior released tags retain the old
deployable source.

Required installed-device checks: setup/pairing, panel editing, gray/teal behavior,
wrist-down/navigation, direct watch cellular commands, HA/server recovery, phone
and watch notification permissions/routing, flight refresh/offline restoration,
and user-authorized physical outcomes. Automated tests do not establish device
receipt or physical completion.

## Source verification — December 1, 2026

BeanKit source `4bda9de` is committed and pushed. The complete Python suite passed
376 tests before the final expiry/capacity corrections; the affected API/APNs
checks then passed 37 tests, followed by all 11 API tests after the capacity fix.
Python compilation and Git diff checks passed. All 163 Swift core tests and both
watch/iPhone SDK typechecks passed on standard `xcode-27` in
[the exact-source validation run](https://github.com/agawlbb/BeanKit/actions/runs/46723974816).
FlightSync source `b97ba2e` is committed and pushed; all 63 publisher, push and
progress tests passed, including three subtests, with Python compilation and diff
checks. Only synthetic targets/credentials and a local test WebSocket were used.

No service image, app archive, deployment, live notification, or physical command
was produced. Test scratch and newly generated compiler caches were removed;
installed dependencies and permanent credentials were preserved. Deployment and
the coordinated app build/release remain pending explicit authorization.
