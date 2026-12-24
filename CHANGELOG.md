# Changelog

This project follows [semantic versioning](https://semver.org).

## Unreleased

- Hosted visualizer at <https://spartan2516.github.io/OrderRift/>, which runs the engine in the browser

## 0.1.0

First release.

- Workflow format with validation for duplicate ids, missing dependencies, cycles and undeclared
  use of another action's result
- Deterministic simulator with atomic actions, isolated state and checkpoint reuse
- Exhaustive exploration of valid orders, or bounded exploration with pair probes and seeded sampling
- Comparison of final state, action results and simulated effects
- Counterexamples reduced to a single swap, with the first divergence and its cause
- Assertions on state, results, action status, effects and permitted effects
- Dependency suggestions marked as verified, unverified or rejected
- JSON reports, CI exit codes, and `check`, `fix`, `replay`, `validate`, `examples`, `demo`, `schema`
  and `ui` commands
- Local visualizer for comparing schedules and applying suggested dependencies
- Six example scenarios, five of them with corrected versions
