# Load Optimizer

Plan appliance cycles and EV charging around your electricity tariff using
existing Home Assistant entities. Learn when an appliance uses energy during a
cycle, compare running costs, and find suitable low-cost or negative-price windows.

Version **1.10.0** captures energy-preserving minute profiles so short heating
bursts are retained in tariff comparisons. Existing learning is preserved; the
richer forecast activates after five compatible complete captures, with explicit
progress and fallback status. It retains recent-cycle duration/energy predictions,
reliable Ofgem benchmarks, dishwasher scheduling, EV advisory plans and optional
dashboards. Development is consolidated on **main**; published stable releases
are the normal update channel. Automatic charger control remains separate work.
See the [estimation guide](docs/estimation-replay.md) for evidence and limitations.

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

In the stable scope described above, EV charging is **advisory** and does not
switch a charger or power plug. Installing the integration does not enable
automatic appliance starting.
Your existing tariff, appliance and vehicle integrations remain required.

## Unreleased Development In This Branch

The development checkout adds bounded overnight wash requests, total-cost extra-run
decisions, required/opportunistic EV modes and optional metered EV switch control.
These are not claims about an installed or published release. Optional EV control
requires configured switch, meter and cable feedback plus a separate Automatic
Charging opt-in; saving settings leaves it off, and reload resets permission off.

Follow the [installation acceptance checklist](docs/installation-checklist.md),
[EV control guide](docs/ev-control.md) and [release readiness](docs/release-readiness.md)
for the development scope, remaining physical tests and publication boundary.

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

Version 1.5 adds an effective-dated Ofgem default-tariff benchmark. Choose the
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
The new automatic EV controller remains outside the public stable package. Do not enable beta updates on an installation
that must remain on stable.

See [release channels and publication](docs/release-channels.md) for the exact
workflow, notification process and limitations of download/installation counts.

## Known Limitations

- Stable EV charging is advisory. This development branch's optional switch
  adapter still requires supervised hardware acceptance; see its separate guide.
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

The README is the front door, not the entire manual. HACS displays versioned
README content; release notes describe each update, and the linked guides
provide setup and troubleshooting detail.

- [Installation and configuration](docs/getting-started.md)
- [Installation acceptance checklist](docs/installation-checklist.md)
- [Compatibility and supported control targets](docs/compatibility.md)
- [Optional Home Connect dishwasher control](docs/dishwasher-control.md)
- [Advisory EV planning and input examples](docs/ev-charging.md)
- [Optional EV switch control (unreleased)](docs/ev-control.md)
- [Dashboards, manual starts and scheduling explanations](docs/dashboard.md)
- [Troubleshooting and support checklist](docs/troubleshooting.md)
- [Migration from the retired add-on](docs/migration-addon-to-integration.md)
- [Release channels, HACS acceptance and statistics](docs/release-channels.md)
- [Development release readiness](docs/release-readiness.md)
- [Changelog](CHANGELOG.md) and [GitHub releases](https://github.com/stevesherry123/load-optimizer-home-assistant/releases)
- [Privacy](docs/privacy.md) and [private vulnerability reporting](SECURITY.md)
- [Contributing](CONTRIBUTING.md), [architecture](docs/architecture.md) and [roadmap](docs/roadmap.md)

Older design documents are historical proposals, not promises of released
features. Use this README, the setup guide and the notes for your installed
release when configuring the integration.
The retired add-on and orchestration packages are no longer distributed; all
supported learning, scheduling, recovery, and appliance controls live in the
integration.
