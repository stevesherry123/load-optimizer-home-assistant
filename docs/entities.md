# Appliance entity reference

In **Developer tools > States**, search for `load_optimizer_1`. These examples
use the default IDs for appliance 1. Use your actual IDs if you renamed entities.
For a second appliance replace `_1_` with its ID in the learning and price
sensors. Native dishwasher controls apply only to ID 1.

For electric vehicles, see the [EV signal reference](ev-charging.md#read-the-ev-signals).

## Learning and prices

| Entity | What to check |
| --- | --- |
| `sensor.load_optimizer_1_power` | Live watts. Compare with the source while the appliance heats. |
| `sensor.load_optimizer_1_cycle_state` | Look for a transition from running back to idle. |
| `sensor.load_optimizer_1_total_runs` | Check whether the learned count increased after completion. |
| `sensor.load_optimizer_1_learned_programs` | Confirm the programme was learned under the expected name. |
| `sensor.load_optimizer_1_last_discarded_cycle` | Check the timestamp and exclusion reason before repeating a test. |
| `sensor.load_optimizer_1_cost_status` | Look for `ready` before relying on a quote. |
| `sensor.load_optimizer_1_cheapest_start` | Suggested time. A request is still needed for automatic control. |
| `sensor.load_optimizer_1_cheapest_cost` | Estimated cost for the suggested option. |

## Dishwasher decisions

| Entity | What to check |
| --- | --- |
| `sensor.load_optimizer_1_automation_explanation` | Start here for a summary of the current decision. |
| `sensor.load_optimizer_1_overnight_readiness` | Look for missing prerequisites before scheduling. |
| `sensor.load_optimizer_1_orchestration_status` | Inspect the attributes below to distinguish a pending request from an earlier outcome. |

- **request** holds the current permission and any planned times. It clears
  when the request ends.
- **run_history** keeps ten recent outcomes. Check the timestamp, result,
  reason and any saved evidence for a [missed start](troubleshooting.md#missed-overnight-starts).
- **cycle_comparison_history** keeps up to 20 completions, newest first.
  [Compare measurements with the original quote](dashboard.md#compare-completed-washes).

## Controls that affect future washes

Use the [supervised setup procedure](dishwasher-control.md#supervised-manual-test)
before pressing a start button. A request can operate a real appliance.

| Entity | Effect |
| --- | --- |
| `button.load_optimizer_1_request_overnight` | Authorise one overnight wash without enabling recurring scheduling. |
| `button.load_optimizer_1_request_now` | Request an immediate start subject to readiness and safety checks. |
| `button.load_optimizer_1_cancel_schedule` | Cancel a pending request. A running wash continues. |
| `switch.load_optimizer_1_auto_mode_enabled` | Allow qualifying door activity to authorise a wash. |
| `switch.load_optimizer_1_auto_negative_price_enabled` | Allow separately eligible, profitable extra runs. |
| `number.load_optimizer_1_door_open_minimum_minutes` | Minimum observed opening for loading detection. Default 2 minutes. |
| `time.load_optimizer_1_overnight_start` | Earliest start for new requests. Default 21:00. |
| `time.load_optimizer_1_overnight_end` | Preferred finish and exclusive start cutoff. Default 07:00. |

Changing the window leaves an existing permission unchanged. To suspend
automatic scheduling, turn off both switches and separately cancel any pending
request. [Review the full control rules](dishwasher-control.md#overnight-window).
