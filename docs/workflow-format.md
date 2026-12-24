# Workflow format

A workflow is one JSON object. Unknown keys are errors, so a misspelled `depends_on` cannot silently
remove a constraint. `orderrift schema` prints the JSON Schema, and `orderrift validate FILE` checks
a file without exploring it.

| Field | Required | Description |
| --- | --- | --- |
| `schema_version` | no | Always `"1"` |
| `name` | yes | Letters, digits, `_`, `.` and `-` |
| `title`, `description` | no | Shown in output |
| `initial_state` | no | A JSON object. Every schedule starts from it |
| `actions` | yes | 1 to 200 tool calls |
| `assertions` | no | Checked after every explored schedule |
| `comparison` | no | What counts as the same outcome |

## Actions

```json
{
  "id": "send_invoice",
  "tool": "invoice.send",
  "args": { "invoice_id": "INV-1" },
  "depends_on": ["update_invoice"],
  "description": "Email the invoice"
}
```

An action runs only after everything in `depends_on`. If any of those failed or were skipped, it is
skipped too.

An argument can use an earlier action's return value. The optional `path` is a
[JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901) into that value:

```json
{ "total": { "$result": "generate_report", "path": "/total_units" } }
```

The action must depend on the one it refers to, directly or indirectly. Anything else is a
validation error.

## Built-in tools

| Tool | Arguments | Behavior |
| --- | --- | --- |
| `state.get` | `path` | Returns a value |
| `state.set` | `path`, `value` | Overwrites a value |
| `state.increment` | `path`, `by` | Adds to an integer. Returns the amount applied, not the total |
| `state.append` | `path`, `value` | Appends to a list |
| `effect.emit` | `channel`, `payload`, `stream` | Records a simulated effect |

The example scenarios also use `invoice.update`, `invoice.send`, `inventory.adjust`,
`inventory.report`, `document.approve`, `document.publish`, `document.share` and `access.revoke`.
They are defined in [`builtin_tools.py`](../src/orderrift/builtin_tools.py).

## Assertions

Every assertion accepts an optional `message`, which is used in reports.

```json
[
  { "type": "state", "path": "/invoices/INV-1/status", "value": "sent" },
  { "type": "state", "path": "/error", "op": "absent" },
  { "type": "result", "action": "generate_report", "path": "/total_units", "op": "gte", "value": 1 },
  { "type": "status", "action": "publish_document", "equals": "ok" },
  { "type": "effect", "channel": "email", "where": { "to": "a@b.example" }, "min": 1, "max": 1 },
  { "type": "permitted_effects", "allow": [{ "channel": "email" }, { "channel": "audit_log" }] }
]
```

- `state` and `result` take an `op`: `equals` (default), `not_equals`, `in`, `contains`, `gte`, `lte`,
  `exists` or `absent`. A missing value fails every operator except `absent`.
- `equals` is strict about JSON types: `1`, `1.0` and `true` are all different.
- `effect` counts effects on a channel whose payload has the fields in `where`. `min` defaults to 1.
- `permitted_effects` fails if any effect matches none of the patterns.

## Comparison policy

```json
{ "comparison": { "effect_order": "stream", "ignore_state": ["/debug/last_run"] } }
```

`effect_order` controls when the order of effects matters:

- `stream` (default): within the same channel and stream
- `global`: across all effects
- `unordered`: never, only which effects occurred

`ignore_state` lists paths to leave out of the comparison. The policy is repeated in every report so
that an exclusion cannot go unnoticed.
