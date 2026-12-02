# BeanKit

BeanKit is a general-purpose iPhone and Apple Watch app backed by one server.
Apps submit commands and fetch data from BeanKit; the server connects to Home
Assistant through its native WebSocket API and accepts updates from FlightSync
and other authorized services. BeanKit holds the Apple notification credentials.

- [Server setup, APIs, and coordinated migration](server/README.md)
- [iPhone and Apple Watch sources](apple-watch/README.md)
- [Durable command contract](COMMAND-OPERATIONS.md)
- [Apple signing and TestFlight](apple-watch/GITHUB-TESTFLIGHT.md)

Gray means command handoff is pending; teal means BeanKit has durably received
and owns the command. The server continues accepted work independently of app
navigation and sends terminal failures to the watch. Physical completion remains
a separate observation.

The custom HA integration is eliminated from deployable source. Its historical
regression fixtures remain under `tests/fixtures/legacy_ha`; the server image
contains only `server/`. The retired relay is not used.

**Current release:** server deployed and iPhone/watch **0.15.1 (54)** available
in the existing Internal TestFlight group. The watch restores its locally selected
last tile; playing podcasts override opening only. Stop Exercise immediately selects
Driving Blue locally while its durable command continues. Server rules, settings,
command outcomes and service calls cannot select tiles. Charging, trip-end vehicle
preparation, messages and FlightSync status handling remain unchanged.

The native HA connection and phone-led provisioning are verified. Keep the existing
pairing, panels and downloaded music; update both apps. FlightSync publishes directly
to BeanKit, and the former custom HA integration is retired. Existing Apple bundle
identifiers and APNs topics are retained. See [release verification](apple-watch/RELEASE.md).

Run Python checks from the root and Swift checks from `apple-watch/`. GitHub source
checks use standard hosted runners. App builds and TestFlight releases require
separate authorization and manual workflow dispatch.

Both original Git histories and release tags remain. See
[repository migration history](REPOSITORY-MIGRATION.md). Never reintroduce Wear OS.
