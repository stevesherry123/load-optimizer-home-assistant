# Troubleshooting

Start with the affected device's entities and attributes in **Developer tools >
States**. Installing through HACS does not configure sources or enable starting.
Do not work around missing data by assuming a device is safe to run.

## Configuration Review

Malformed appliance YAML, duplicate IDs/keys/policies, non-finite numbers,
invalid scheduling fields and ambiguous quoted permission flags are rejected
before saving. The form keeps the submitted values; correct the indicated field
and review again. Remove legacy `reset_instance_ids` instructions from an
ordinary appliance setup/edit. An existing appliance's ID is its learning
association, not a display label to rename.

The review can warn about missing/unavailable entities or wrong W/kWh units
without blocking setup. Fix the source integration or use correctly converted
template sensors; the integration does not convert appliance units for you.
Cancelling the review leaves the saved configuration unchanged. A known active
capture or queued request blocks saving changed sources: wait for completion,
or explicitly cancel only the request if that is your intent. No wash is stopped
and no request is cancelled automatically by this form.

## Learning And Recommendations

| Symptom / state | Meaning and next check |
| --- | --- |
| Integration is absent from Add integration | Restart HA after HACS download, then refresh the browser. Check HA logs if it still fails. |
| `configuration_required` | Appliance definitions are missing or unusable. Check the Instances YAML list and power sensor reference. |
| Runtime `ready`, but no cost recommendation | Runtime health is not tariff or policy readiness. Inspect the appliance's `_cost_status` attributes. |
| Power / energy `unavailable` | Verify the source entity exists and has a numeric value in W / kWh. Do not paste a switch or raw kW / Wh values. |
| Cycle remains `running` | It may still be above the activity threshold or waiting for low-power finish scans. Check the actual appliance and its source readings. |
| Count has not increased immediately | Allow the finish scans. Check `_last_discarded_cycle` for short, interrupted or poor-quality captures; rejected captures do not increment learning. |
| Learned as `Default` | No usable programme source was captured. Configure an actual programme sensor if available; otherwise use an explicit `Default` recommendation policy. |
| `tariff_not_configured` | Configure a forecast entity or additional rates events. A current-price sensor alone is insufficient. |
| `no_eligible_programs` | Check explicit programme policies first. Also inspect programme diagnostics for cooldowns, time constraints, blocked windows and unpriced candidates. |
| `insufficient_profile` | No usable completed power profile yet. Check capture quality and finish a normal cycle. Do not fabricate learning to clear it. |
| Price appears 100 times too large / small | Check `gbp_per_kwh` versus `p_per_kwh`, then compare the published current price with your supplier. Avoid double conversion. |
| Tomorrow absent | Check the supplier's next-day rates event attributes. Publishing time varies; complete coverage is needed for each candidate cycle. |

For ID `1`, the prefix is `sensor.load_optimizer_1`. Useful attributes include
the catalogue's `programs`, cost status `program_diagnostics` and the tariff
horizon's coverage information. An entity state and its reason may differ:
inspect both rather than treating every `not_ready` as the same fault.

Confidence measures the learned profile's amount and consistency of data. More
repeatable valid cycles generally improve it, but a fixed number of runs does
not guarantee 100%. Recommendation eligibility and automatic-start confidence
are separate checks.

## Dishwasher Starts

The orchestration status attribute `last_start_decision_snapshot` retains the
request used when the last execution attempt began, including its capture time.
It is separate from `shadow_decision`, which describes the current evaluation.
Older saved installations have no historical snapshot until a new attempt; the
integration does not reconstruct one from today's recommendation. The legacy
text entity is limited to 255 characters; inspect the orchestration attribute
for the full structured record. Live connection, door and operation readings
remain current telemetry, not historical interlock evidence.

- **`shadow`:** native control is inactive. Completing learning or filling control
  references does not activate it. Follow the fresh-install
  [control guide](dishwasher-control.md), or the separate legacy migration guide.
- **Recommendation visible, no wash queued:** a plan is not a start request.
  Check ownership, the two automatic opt-ins and Automatic Scheduling's reason.
- **Queued but not started:** inspect queued time, last attempt, connection,
  door, remote-start permission, operation state and confidence. Do not press
  another button to test unless you intend a real wash.
- **Manual programme absent:** check the configured live Home Connect programme
  selector and its supported options. Manual selection does not use automatic
  cooldowns, but still requires a physically ready appliance.
- **Free/negative programme absent:** check its explicit negative-price policy,
  run allowance, usable pricing and window fit. A promotional calendar does not
  enrol you in an offer. Stable v1.5.7 does not turn calendar events into zero
  prices. The beta.9 Power Up feature requires an explicit eligible-account
  `free_window_entity`; see [free-electricity calendar pricing](power-up-pricing.md).
  An unavailable calendar supplies no promotional price, while Power Down
  remains a no-run constraint. Include the exact installed version.
- **Dishwasher has its own start timer:** beta.9 distinguishes Bosch
  `DelayedStart` from washing and protects that timer from optimizer commands.
  The next explanation update explicitly shows it as waiting, not washing,
  alongside any separate optimizer request. Change the timer on the appliance
  if that is your intent; a manual override does not bypass this safety check.
- **A particular programme is cooling down:** the next dashboard-template
  update lists its automatic eligibility time. An explicit selected-programme
  manual request bypasses programme cooldowns, not connection, door, operation
  state or remote-start checks. The automatic 30-minute retry interval is a
  different limit and is identified separately.

Disable automatic modes and cancel pending requests if you need to investigate
without a scheduled start. This does not stop an already running wash.

## EV Planning

Inspect the EV Status entity's `reason` attribute:

| Reason | Next check |
| --- | --- |
| `missing_battery_percent` / `missing_battery_capacity` | Correct numeric sensor references, percent and usable kWh. |
| `vehicle_not_connected` | Check explicit text connection status, including unknown/unavailable. See the binary-status adapter in the EV guide. |
| `no_tariff_periods` / `tariff_error` | Inspect future-rate attributes and price-unit settings. |
| `insufficient_tariff_coverage` | Not enough whole charging slots before the deadline. Recheck the deadline, charging power and available rates. |
| `target_shortfall` (development) | Useful partial charging is recommended; review projected battery level, remaining kWh and deadline. |
| `no_slots_below_price_ceiling` (development) | Normal opportunistic waiting; check the ceiling and published prices. |
| `deadline_passed` (development control) | The session's fixed deadline expired. It cannot roll to tomorrow without a new permission session. |
| `control_inputs_changing` (development control) | Sources changed during three calculation attempts. Wait for consistent readings; no new command is allowed from that plan. |
| `invalid_charging_inputs` / other `invalid_*` | Check finite numbers, efficiency as a fraction, percent bounds and units. |
| `target_already_met` | Normal result: no slots are required and charge-now stays off. |

An EV plan does not prove a charger is receiving commands. Stable planning is
advisory. In the development build, optional control has a separate Automatic
Charging switch and control status. Do not infer physical charging from the plan.

For `tariff_error`, use a future-rate event with published attributes, not an
Octopus current-rate-only sensor. The development build can combine current-day
and next-day events. Empty tomorrow data does not erase known today slots or
make tomorrow free.

For optional development control, read Status > control > summary. An unavailable
switch prevents a guaranteed power cut. A stale/unknown meter cannot confirm
delivery; a reported car fault must not be dismissed because its value stopped
changing. After a timeout or reload, keep permission off, verify the physical
charger is stopped and use Confirm Charging Stopped only with fresh off/low-power
readings. See [the control recovery guide](ev-control.md). Never bypass freshness
checks or replay an uncertain command merely to clear the displayed blocker.

## Dashboards And Support

Use the [one-appliance starter dashboard](dashboard.md#start-with-one-appliance)
first. Entity-not-found errors usually mean a mismatched appliance ID or copied
EV name. Rich chart errors can also mean ApexCharts Card is not installed.
Unknown cost values before learning are not missing entities. Keep customised
dashboard files outside `custom_components/` so HACS updates cannot replace them.

For a [GitHub issue](https://github.com/stevesherry123/load-optimizer-home-assistant/issues),
include the exact integration release, HA version, load type, expected and actual
result, relevant state/reason and reproduction steps. Download diagnostics from
the integration/device page, review the contents and share only redacted data.
Use [private reporting](../SECURITY.md) for suspected security problems. Never
attach tokens, full configuration, private backups or unreviewed screenshots.

## Overnight coverage evidence (1.8.1)

The overnight recommendation reports its required start/end and `covered_until`.
A failed coverage check may also report `coverage_issue`: `gap` (with
`next_priced_start`), `overlap`, `invalid_interval`, or
`rates_end_before_required_finish`. A short search horizon keeps its distinct
`overnight_search_horizon_incomplete` reason; increasing rates alone cannot fix
a search that does not reach the authorised window.

When a saved request first notifies a scheduling wait, its event preserves only
these timestamps, booleans and known reason codes. Later scans cannot overwrite
that record with a moving cursor. Supplier metadata and raw source payloads are
not copied. Existing notification deduplication and all start safety checks remain.
Old events without this evidence remain readable; they cannot prove the exact
source gap retrospectively. Use the record from a recurrence alongside provider
startup and rate history before assigning a root cause.

### Ofgem benchmark refresh failures

From 1.9.0, a failed refresh exposes a bounded error_detail and next_retry_at.
Retries start after 15 minutes and back off to at most six hours; the hold survives
restart and concurrent refreshes share one request. The first failure and later
recovery are logged. A still-applicable cached regional value is marked stale;
an expired or differently configured value is never returned as current.
The benchmark is separate from the actual tariff used for dishwasher scheduling.
Current official table titles omit the comma before single rate; 1.9.0 accepts
both forms without admitting multi-rate or gas tables. Do not work around this
by entering a made-up reference or changing your electricity tariff.
