# Load Optimizer

Load Optimizer learns how your appliances use electricity and compares start
times against your tariff in Home Assistant. It can schedule a compatible
dishwasher with your permission. EV charging recommendations are advisory.

[Five-minute setup](docs/quick-start.md) · [Compatibility](docs/compatibility.md) · [FAQ](docs/faq.md) · [All guides](docs/README.md)

## How much could I save?

Imagine a wash uses 0.7 kWh heating water and 0.1 kWh later. At 30p/kWh
throughout, electricity costs 24p. Move the heating phase to 10p/kWh and
leave the rest at 30p/kWh, and the same wash costs 10p. That's a **14p
saving** in this example. Your result depends on when your appliance draws
power and which prices are available inside your window.

[View real dashboard examples](docs/gallery.md) · [See how scheduling works](docs/how-it-works.md) or
[set up the starter dashboard](docs/dashboard.md#start-with-one-appliance).

## What's new in 1.11.2

Each appliance's **Optimizer Status** sensor now reports forecast accuracy
by programme in the `forecast_accuracy` attribute. Tracking begins after
upgrade. Manual runs without a matched forecast count as unquoted.

For duration (minutes), energy (kWh) and electricity cost (pence), `n` counts
matched readings, `bias` is the average measured value minus the forecast,
and `mae` is the mean absolute error. Positive bias means the estimate was
too low. Missing readings do not count as zero. Totals outlast the 20 recent
observations and clear when the appliance's learning data is reset.

Compatible Bosch option sensors provide additional evidence for future
comparisons. This release keeps scheduling and prediction rules unchanged.

### Included since 1.11.1

Completed washes now use the measurement from the same scan even when the
dashboard sensors refresh at different times. The last unmatched forecast can
recover a retained measurement when the programme and timestamps agree.
Refresh the **Last measured cycle** card in copied dashboards to handle
fractional seconds in finish times.

### Included since 1.11.0

- [Compare forecast and recorded electricity costs](docs/dashboard.md#electricity-comparison)
  for new washes, including free and negative-price periods.
- [Check setup and follow a wash](docs/dashboard.md#setup-and-timeline)
  from permission through start attempts and confirmation.
- [Download a troubleshooting report](docs/troubleshooting.md#support-report)
  with setup checks and recent scheduling reasons.

After updating, restart Home Assistant. Keep your existing entry. If you copied
a dashboard, bring the new cards into your copy to see them. Earlier washes
keep their saved data and do not receive retrospective prices.
See the [changelog](CHANGELOG.md) for earlier releases.

## Stable Features

- **Appliance learning:** capture completed cycles from power and energy sensors,
  retain learned programme profiles, and estimate costs across tariff periods.
- **Overnight dishwasher scheduling:** save one-wash permission, use configurable
  start windows, recover when prices return and consistently enforce travel deadlines.
- **Scheduling recommendations:** compare programmes and start windows using
  configured deadlines, programme policies and automatic cooldowns.
- **Operating costs:** include configured electricity, consumables, water and wear
  costs; rank optional profitable extra runs by net benefit per run.
- **Optional dishwasher controls:** opt into Home Connect / Bosch-style controls
  with connection, door and already-running safety checks. Manual programme
  requests bypass automatic cooldowns, not physical safety checks.
- **EV advisory plans:** choose required charging with visible target shortfalls
  or opportunistic charging under a price ceiling. These plans do not control a charger.
  Review [charging signal semantics](docs/ev-charging.md) before upgrading external automations.
- **Ofgem comparison:** choose a GB electricity region and payment method for a
  daily cached, effective-dated default-tariff unit-rate benchmark.
- **Optional dashboards:** a standard-card template, plus a richer chart example
  with tariff-local time, 24/48-hour coverage, benchmark and current-time markers.

EV charging is **advisory**: Load Optimizer does not switch a charger or power
plug. Installing the integration does not enable automatic appliance starting.
Your existing tariff, appliance and vehicle integrations remain required.

## HACS Installation

Load Optimizer is included in the default HACS catalogue.

1. Open **HACS** in Home Assistant and search for **Load Optimizer**.
2. Download the integration, choosing the latest **stable GitHub release**.
3. Restart Home Assistant.
4. Go to **Settings > Devices & services > Add integration**, then search for
   **Load Optimizer** to configure it.

If it does not appear in your HACS catalogue, use **Custom repositories** as a
fallback. Add the following URL with category **Integration**, then download
**Load Optimizer** and follow the restart and configuration steps above:

```text
https://github.com/stevesherry123/load-optimizer-home-assistant
```

Do not choose a development branch for a normal installation. Catalogue
inclusion was [approved and merged](https://github.com/hacs/default/pull/11744)
on 2 November 2026. Existing custom-repository installations do not need to be
removed or recreated; keep your configured integration and its learning data.

Home Assistant **2026.10.2 or later** is required. When using BottlecapDave's
Octopus Energy sources, version **19.2.1 or later** is required. Other tariff
providers do not require that integration. The Ofgem benchmark is for
Great Britain; other supplier integrations can supply compatible tariff data.
No Octopus API token, separate app, or AI subscription is required.

Start with the [setup guide](docs/getting-started.md) and
[compatibility table](docs/compatibility.md). Configure one
learned-appliance hub containing all your appliance instances; EV planning uses
separate entries. Existing settings can be edited through the integration's
**Configure** cog, including EV settings without recreating the entry.

Your first milestone is a completed learned cycle and a priced recommendation,
not an automatic start. The setup example includes the explicit programme policy
needed to make a learned profile eligible. See the separate
[Home Connect control](docs/dishwasher-control.md) and
[advisory EV](docs/ev-charging.md) guides for their additional requirements.

## Add-on Migration

To migrate the existing add-on, create a Load Optimizer integration entry with
load type `learned_appliance`, paste your existing add-on `instances_yaml` and
tariff settings, then import the old `/data/load_optimizer.json` database with
the `load_optimizer.import_legacy_state` service.

See the [migration guide](docs/migration-addon-to-integration.md). Stop the old
add-on before activating the integration so two runtimes cannot capture or
control the same appliance concurrently. Keep its database and backup until
the imported counts and a new complete cycle are verified.

The old add-on distribution is retired. Do not add this repository to the
Home Assistant add-on store. The compatibility engine and explicit administrator
import action remain available for migration; ordinary new installations need
no legacy database.

## Optional Dashboard

The HACS installation includes an optional dashboard template covering
integration health, appliance plans, EV charging, and learned-cycle data. It is
not automatically added to your sidebar and its example entity IDs must match
your installation. See
[`docs/dashboard.md`](docs/dashboard.md) for the short installation step.

To display the Ofgem default-tariff benchmark, choose the
electricity region and payment method in the integration setup or options. Load
Optimizer checks Ofgem's official tables daily, caches the last validated
value, and exposes it as a native sensor for the tariff chart. This is a
comparison benchmark, not a price limit on dynamic tariffs such as Agile.

## Updates And Betas

Normal users are offered stable GitHub releases. Pushing a branch, merging to
`main`, or creating a tag alone does not publish a new stable update.
Beta testers explicitly enable prereleases in HACS. Update installation is a
user action unless they have configured their own automatic-update automation;
integration code changes require a Home Assistant restart to take effect.

Tariff history, historical analysis, portable history import and optional AI
summaries are included as **optional experimental features**. They are not
required for dishwasher scheduling, and AI generation remains manually requested.
EV planning remains advisory in the stable release.

See [release channels and publication](docs/release-channels.md) for the exact
workflow, notification process and limitations of download/installation counts.

## Known Limitations

- EV charging is advisory, not a built-in charger switch controller.
- Appliance setup uses YAML definitions; a fully guided appliance editor is
  planned. Only one learned-appliance hub is supported.
- Native dishwasher control currently targets appliance ID `1` and requires
  Home Connect references plus explicit activation. Other appliance types do not
  inherit a generic start controller from learning support.
- The packaged dashboard is a standard-card template. The richer tariff-chart
  example requires ApexCharts Card and installation-specific entity edits.
- Ofgem is a comparison benchmark, not a ceiling on Agile prices. Select the
  electricity region used by your meter's tariff, not a general geographic label.
- Home Assistant unavailable/unknown states and incomplete future tariffs can
  leave a recommendation waiting. Do not turn missing data into a start command.

## Support And Development

Report faults with the release number, Home Assistant version and redacted
diagnostics in [GitHub Issues](https://github.com/stevesherry123/load-optimizer-home-assistant/issues).
Never post access tokens or a full private configuration. See the
[contribution guide](CONTRIBUTING.md) for release-channel and testing rules.
The [validation guide](docs/validation.md) provides the matching local/CI
environment and complete acceptance runner.

For a suspected vulnerability, use the private reporting route in
[SECURITY.md](SECURITY.md), not a public issue. See
[data handling and privacy](docs/privacy.md) before sharing logs, dashboard
screenshots or older diagnostic downloads. The integration adds no telemetry.

The [release-channel guide](docs/release-channels.md#catalogue-acceptance) distinguishes custom
repository installation from inclusion in HACS's default catalogue.

## Documentation

Browse the [guide index](docs/README.md) for setup, daily use, troubleshooting,
developer references and historical design notes. For changes in your installed
version, check the [release notes](https://github.com/stevesherry123/load-optimizer-home-assistant/releases).
