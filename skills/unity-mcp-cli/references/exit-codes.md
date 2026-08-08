# Exit Codes

Read this reference when a command fails or when scripting retry behavior.

| Code | Meaning | Retry guidance |
|---:|---|---|
| 0 | Success | No retry needed |
| 1 | Argument or configuration error | Fix input or configuration |
| 2 | Unity instance missing or not ready | Retry only after readiness or selection changes |
| 3 | MCP Server startup or communication failure | Inspect stderr and server configuration |
| 4 | Unity tool failure | Inspect the structured tool error |
| 5 | Timeout | Retry only when the operation is safe to repeat |
| 6 | Batch partially failed | Inspect completed step results before retrying |

Do not retry configuration errors or ambiguous instance selection unchanged. Before retrying any
write after a timeout, verify whether the first attempt already produced its side effect.
