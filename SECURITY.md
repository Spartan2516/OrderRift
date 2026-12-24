# Security policy

## Supported versions

Security fixes are made to the latest release.

## Report a vulnerability

Please do not open a public issue. Use
[private vulnerability reporting](https://github.com/Spartan2516/OrderRift/security/advisories/new)
and include the version, the steps to reproduce the problem and its impact. This is a personal
project, so replies are best effort.

## What to expect from OrderRift

- **Workflow JSON is treated as untrusted data.** It cannot name code to run. It can only refer to
  tools that are already registered.
- **`--tools FILE` runs Python code** with your permissions. This is intended. Do not use it on files
  you do not trust.
- **The visualizer's server is for local use.** It listens on `127.0.0.1`, has no login, and rejects requests
  with a foreign `Host` or `Origin`. Do not expose it through a proxy.
- **Exploration uses CPU and memory.** The order limit bounds the number of schedules, not the time
  they take. Run workflows from untrusted sources with a low limit and an external timeout.

A way to run code through workflow JSON, read files through the visualizer's server, or reach that
server from another website is a vulnerability.
