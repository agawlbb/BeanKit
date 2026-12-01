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

**Migration status:** the Tier 4 server is deployed. The owner authorized the
ten-year HA token, app release and coordinated cutover. HA authentication and state
synchronization are verified using the privately supplied token. Version 0.14.2
(51) is available in Internal TestFlight. The running HA integration remains active until
pairing and service routing are migrated. The deployed phone-led provisioning API
lets the updated phone transfer setup to its connected watch while retaining
panels and downloaded music. Existing Apple bundle identifiers and APNs topics
are retained. FlightSync enables its BeanKit publisher through private runtime
configuration; the new app no longer connects directly to FlightSync.

Run Python checks from the root and Swift checks from `apple-watch/`. GitHub source
checks use standard hosted runners. App builds and TestFlight releases require
separate authorization and manual workflow dispatch.

Both original Git histories and release tags remain. See
[repository migration history](REPOSITORY-MIGRATION.md). Never reintroduce Wear OS.
