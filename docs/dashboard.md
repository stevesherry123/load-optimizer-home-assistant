# Optional Dashboard

[Explore the dashboard gallery](gallery.md) to choose a template and see how a quote differs from a queued wash.

The full and beta templates include a **Cycle costs** card showing
electricity, consumables, water, wear, total cost and unconfigured assumptions.
See [operating costs](operating-costs.md) for the calculation and configuration.

The **Last measured cycle** card in the bundled and full dashboards shows the
latest cycle accepted for learning. It identifies the source of the energy
total and shows the optional counter reading as a cross-check. A separate line
reports current counter availability. If a newer capture was excluded from
learning, the card shows its timestamp and reason alongside the older result.
The dashboard continues to label scheduled electricity costs as estimates.

## Setup and timeline

The packaged and full dashboards include **Setup checks** for appliance 1.
A detected tariff feed can still have gaps. Check the priced recommendation
separately. Optional control can stay in shadow mode for learning.

**Dishwasher timeline** shows up to 20 recent events across washes in home
time, oldest first. Compare programme and time with the pending request.
An attempted command can fail or remain unconfirmed. Check the appliance
before making another request. Events are saved with the scheduler state.
An interrupted command sequence can leave an incomplete history.

## Electricity comparison

The updated **Last measured cycle** card prices new power captures using the
effective rates available at each scan. It splits consumption at rate boundaries
and includes applicable free and manual price windows. This reconstructs the
electricity component only. Supplier revisions after capture, standing charges,
water, detergent and wear are excluded. Your final bill may differ.

A positive difference means the wash took longer, used more energy or cost
more than forecast. A negative difference means less. The comparison requires a matching
start and finish in the retained history. A manual wash can show a measured
cost without a forecast. Old captures, incomplete prices and gaps longer than
three minutes between readings have no reconstructed price. Existing dashboard
copies need the updated card YAML to show these fields.

## Compare completed washes

Open **Developer tools > States**, find the dishwasher orchestration status
(usually `sensor.load_optimizer_1_orchestration_status`) and expand
`cycle_comparison_history`. No dashboard edit is needed. The newest entry
comes first. Up to 20 completions survive restarts.

1. Identify the wash by `capture_started_at` and programme.
2. Compare `forecast.energy_kwh` with `measurement.energy_kwh`. Check
   `energy_source` before comparing the result with a plug counter.
3. Compare the planned `forecast.finish` with `measurement.finish`.
   `completion_recorded_at` is when the integration logged the result.

A missing forecast means the integration could not match a confirmed start.
Missing measurements are unknown, never zero. The Last measured cycle card
can show an older wash if the latest capture was excluded from learning.

The forecast's `electricity_cost_pence` covers electricity alone.
`quoted_cost_pence` can include other configured costs. Both are estimates.
For new captures, `measurement.electricity_cost_pence` holds the reconstructed electricity cost when available. To check it independently, use the [offline cost comparison tool](../dev/reconcile_cycle_cost.md)
with captured power and tariff data to reconstruct observed electricity cost.

## Scheduling Controls

The full and beta dashboards show **Next wash** separately from a
recommendation. The beta dashboard provides **Schedule one wash**, **Start now**
and **Cancel pending schedule**, plus an advanced selected-programme start.
The full dashboard exposes the same native actions in Scheduler Controls.
These actions require configured, active native dishwasher control and retain
the physical safety checks. Updating dashboard YAML alone does not install the
matching integration code or activate control.

| Display | Meaning |
| --- | --- |
| One wash authorised; waiting for a plan | Permission is saved, but no start is queued while prices or eligibility checks remain unresolved. A retained previous estimate is not a live queue. |
| Programme queued | A programme and expected start/finish have been selected, with the original authorised start window shown. |
| Starting | Start checks or commands are underway; running has not been confirmed. |
| Dishwasher is washing | The appliance reports that it is running. A learning capture alone does not establish this state. |
| No wash queued | There is no pending start. The summary explains cancellation, expiry or the most recent blocked request when applicable. |

If no cycle fits completely, **Later finish** explains that the chosen start is
inside the authorised window while completion falls afterwards. Times in Next
wash are shown in Home Assistant's local timezone, including BST/GMT labels.

**Overnight Start** and **Dishes Ready By** configure future requests. Window
settings use the configured tariff timezone, shown in the Window settings card.
An existing request keeps its original window after defaults change. Dishes
Ready By is the preferred finish; a separately configured travel deadline remains
a hard constraint. The full template shows the old optional travel controls only
when their external helpers exist.

**Schedule after loading (door rule)** is optional and off by default. Explicit
scheduling does not require it. **Profitable extra runs** is a separate opt-in;
authorising one normal wash does not enable extra runs. Both switches retain
their existing entity IDs.

Readiness and recent decisions use readable descriptions. New event records
store a `description` alongside the original machine reason for diagnostics;
older records remain readable through a generic or known-reason fallback.
Ordinary status reads and event records do not send routine notifications.
An estimate-only revision does not change the pending wash timings. A routine
coverage refresh with the same plan does not create another decision record.
Cancellation clears pending permission and never stops an active wash.

In the beta dashboard, **Execution record** separates the estimate used to
choose an overnight wash or profitable extra wash from the start attempt and
reported result. The extra-wash record includes the estimated net benefit, even
when it is smaller than the normal price display precision. New estimates
retain their electricity and configured non-electricity costs, plus
up to eight effective rate periods with estimated energy. The table identifies
contracted rates, free calendar rates and manual price overrides without saving
calendar names or account details. Longer estimates show how many periods are
omitted; the total still includes them. Old records and explicit programme
overrides do not acquire a rate breakdown from today's data. These are modelled
costs at planning time, not a bill or a measurement of what the wash used.

## Start With One Appliance

For the [new-install guide](getting-started.md), start with
[`examples/one-appliance-dashboard.yaml`](examples/one-appliance-dashboard.yaml).
It contains only learning and recommendation sensors for appliance ID `1`:
no Volvo entities, additional appliances, custom cards or physical-control buttons.
Change the `load_optimizer_1_` prefix if using a different appliance ID.

Create an empty dashboard in **Settings > Dashboards**, open it in edit mode,
then use its **Raw configuration editor** to paste the example's contents. Use
a new dashboard, not the raw editor of an existing dashboard you want to keep.
The dashboard is stored in your HA configuration and HACS will not overwrite it.
Its contents are YAML even though this is called a storage-mode dashboard.

Before learning a complete cycle, cost and programme values can be unknown or
waiting. That is different from an entity-not-found error. See
[troubleshooting](troubleshooting.md). This small dashboard intentionally has no
price graph; the richer chart example below is a separate optional installation.

## Larger Dashboard Template

The HACS package includes a standard Lovelace YAML dashboard at:

```text
/config/custom_components/load_optimizer/dashboard.yaml
```

The integration does not automatically add a sidebar dashboard. For a YAML-mode
dashboard, first place your customised copy outside `custom_components/`, for
example at `/config/dashboards/load_optimizer.yaml`. HACS replaces files under
`custom_components/load_optimizer/` during updates; do not edit the packaged
file in place. Create the destination directory if needed.

Merge the following into the existing `lovelace:` section of `configuration.yaml`,
without adding duplicate top-level keys or discarding other dashboard entries:

```yaml
lovelace:
  mode: storage
  dashboards:
    load-optimizer:
      mode: yaml
      title: Load Optimizer
      icon: mdi:home-lightning-bolt-outline
      show_in_sidebar: true
      filename: dashboards/load_optimizer.yaml
```

The dashboard is a template, not automatic entity discovery. It uses only
standard Home Assistant cards and integration entities. The examples assume
appliance IDs 1, 2 and 3 and a Volvo-titled EV entry. Remove views/cards for loads
you do not have and replace EV entity IDs with those shown on your EV device.
Optional diagnostic entities may be disabled or unpublished in your settings.

Check configuration before restarting HA to register a new YAML-mode dashboard.
Alternatively, paste the template into a new storage-mode dashboard's raw editor
as above. Neither method deletes or replaces your existing dashboards. Your copy
does not automatically acquire later template improvements; review and adopt
those separately rather than overwriting local customisations.

## Automatic Scheduling Explanation

The Overview and Appliances views include an Automatic Scheduling card in the
full and standard templates respectively. It separates a candidate recommendation
from a saved start request: a ready programme is not a promise that a wash will
start. It shows the queued programme/time, last automatic request, actual start
attempt, learning confidence, outstanding safety checks and recent decisions.

`sensor.load_optimizer_1_automation_explanation` supplies the reasons from the
native scheduler, rather than reproducing the scheduling rules in dashboard
templates. An already-used overnight reservation is amber, not green. Scheduling
events are bounded to the most recent 20 and stored with the native controls,
so diagnosis does not depend on Recorder being enabled for optimizer sensors.
Existing history is not reconstructed or guessed during an upgrade.

The scheduling explanation distinguishes the dishwasher's own
delayed-start timer from a wash in progress. A separate optimizer request, if
present, is still displayed; the explanation does not cancel or modify it.
Automatic programme cooldowns list their next eligible home-time dates. These
do not restrict explicit selected-programme manual requests, which still require
the normal physical safety checks. Missing power, no-run and free-electricity
calendar sources have separate messages; unavailable promotional pricing must
not be treated as a confirmed free session.

Dates use Home Assistant's configured home timezone, including its timezone
abbreviation, even when the dashboard is opened while travelling. The card falls
back to the existing queue and attempt records on older integration versions.
It does not start, cancel or re-arm a wash. The new sensor and durable reasons
require the scheduling-diagnostics update; adding the card alone does not fix
older scheduling behaviour.

Manufacturer updates can produce short power captures. A rejected capture without
a newly learned wash or an observed Bosch running operation must not confirm a
wash or cancel its pending overnight request. A real observed wash may still
complete without entering learning, for example if its capture was interrupted.
Startup, forecasts and programme selection were verified live on 9 October.
A subsequent real MixedLoad wash completed with its learning increment
confirmed, passing the physical-cycle publication gate. These checks cover the
owner's appliance, not every model; unfamiliar installations should verify a
completed learned cycle before enabling automatic control.

## Manual Programme Selection

The override dropdown follows the configured dishwasher's live programme selector,
with its last known options retained while the appliance is unavailable. It is
not restricted by learning confidence or automatic programme cooldowns.

Select a programme such as MixedLoad, then press **Start Selected Program Now**
to request it immediately. Explicit manual starts work even without a ready cost
recommendation. Scheduled selected-programme requests use manual candidate windows
when available, without automatic cooldown filtering. Normal connection, closed
door, remote-start and already-running checks still apply. The automatic engine
retains its existing cooldowns; manual requests do not silently re-arm automation.

## Current Price Colours

The current import-price tile optionally uses
[card-mod](https://github.com/thomasloven/lovelace-card-mod), installed through
HACS as a dashboard resource, using a release compatible with your HA version.
Its background is light green below the regional
Ofgem benchmark, light yellow when equal, and red above it. Comparisons use
two decimal places in p/kWh so visually equal prices are not marked higher or
lower because of hidden precision. Missing, unavailable or non-finite values
keep the normal neutral background. Both source entities are watched, so a
tariff update or a new benchmark changes the colour without a reload.

The Ofgem tile remains neutral. Without card-mod, both tiles remain usable
standard Home Assistant tiles, but comparison colouring is not applied. This
optional styling does not affect scheduling, learning or the daily benchmark
lookup, and does not require a Home Assistant restart.

The richer example dashboards under `homeassistant/dashboards/` use
`apexcharts-card`. Their future-price axes are formatted in the tariff timezone
published by Load Optimizer, not the viewing browser's timezone. This keeps the
tariff-day view aligned when opened while travelling. It shows today's 24 hours
until next-day data arrives, then today and tomorrow across 48 hours. The Ofgem
benchmark and Now lines use the same tariff-local time basis. These richer
examples are not automatically installed by HACS. Existing copies must be updated
from `homeassistant/dashboards/full/load_optimizer_dashboard.yaml` to receive chart
fixes; upgrading the integration alone does not overwrite a user's dashboard.

The chart uses real UTC instants internally and explicitly formats tariff-local
axis labels and tooltips (including BST/GMT). Its day range and Now marker do not
follow the viewing browser's day or the profile's local/server preference. London
clock-change days cover 23 or 25 actual hours rather than dropping or duplicating
the repeated hour. The 24h/48h labels mean one/two tariff calendar days.

## Power Up Prices On The Chart

The full-dashboard template plots **Effective import price**
from `sensor.load_optimizer_1_current_energy_price`'s `chart_price_periods`
attribute. Verified configured Power Up intervals appear at zero, including
future events and events that start partway through a tariff slot. The chart
uses tariff-local today/tomorrow boundaries and retains the existing 24/48-hour
layout, Ofgem reference and Now marker.

The integration supplies already normalised p/kWh prices; the browser does not
interpret calendar states as free electricity or apply a second GBP conversion.
Calendar changes/cancellations refresh the data at the integration scan and the
chart's one-minute refresh. Failed calendar reads remove promotional pricing,
not the contracted rates. Free events cannot fill missing tariff periods. Manual
special-price controls keep their existing precedence. This is effective
planning cost, not a supplier billing statement; raw tariff history is unchanged.

The compact chart feed is limited to two tariff-local days and a bounded payload.
It retains every accepted event boundary rather than downsampling zero-price
intervals. An oversized feed is withheld with an explicit `chart_price_status`,
not drawn partially. An older backend without this attribute retains the prior
raw-rate chart; an explicitly empty new feed does not fall back to stale rates.
Both integration code and the customised full-dashboard chart must be updated
to use this feature. Packaged template changes do not overwrite an existing copy.
