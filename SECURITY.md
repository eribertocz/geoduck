# Security policy

## Supported versions

Security fixes go to the latest release published on
[plugins.qgis.org](https://plugins.qgis.org/plugins/geoduck/) and on
[GitHub Releases](https://github.com/eribertocz/geoduck/releases).

## Reporting a problem

Please **do not** open a public issue for a security problem. Report it privately through
[GitHub security advisories](https://github.com/eribertocz/geoduck/security/advisories/new).

Include the GeoDuck, QGIS and DuckDB versions (**? › Environment diagnostics**), what an attacker could do, and
the steps to reproduce it. You will get an answer within 7 days. Once a fix is released, the advisory is
published with credit to you, if you want it.

## What GeoDuck does and does not do

- It runs entirely inside QGIS and sends no data anywhere.
- It never installs or changes Python packages, DuckDB extensions or settings of other plugins by itself; it
  shows the command and the user runs it. The DuckDB `spatial` extension is the only one installed and loaded by
  default, from the official DuckDB repository.
- It asks before statements that delete data and before installing an extension that is not official.
