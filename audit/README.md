# audit/

This directory stores agent run logs produced by `main.py`.

During a run, the agent appends structured JSON lines to `agent.log`.

## Log Format

Each line is a JSON object representing one step's action:

```json
{
  "timestamp": "2026-02-20T14:32:07.123456",
  "step": 2,
  "action_number": 4,
  "tool": "click_element",
  "args": {"element_id": 7},
  "success": true,
  "message": "Clicked element [7] — 'Submit'",
  "duration_ms": 312
}
```

### Fields

| Field | Type | Description |
|---|---|---|
| `timestamp` | ISO-8601 string | When the action was executed |
| `step` | int | Plan step number (1-based) |
| `action_number` | int | Action index within the step |
| `tool` | string | One of the 11 agent tools |
| `args` | object | Tool arguments |
| `success` | bool | Whether the action succeeded |
| `message` | string | Human-readable result description |
| `duration_ms` | int | Action execution time in milliseconds |

## Notes

- `agent.log` is not committed to git (listed in `.gitignore`).
- This directory is tracked via `.gitkeep` so the folder exists after a fresh clone.
- Logs rotate automatically when they exceed 10 MB (one backup kept).
