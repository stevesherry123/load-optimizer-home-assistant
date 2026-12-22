# Getting Started

Start with one appliance, learn one complete cycle, then check its running-cost
recommendation. Automatic starting is a separate, optional step.

## Before Installation

- Use Home Assistant 2026.10.2 or later, HACS, and a stable GitHub release.
- Octopus Energy sources require BottlecapDave's integration 19.2.1 or later.
- Install your tariff and appliance integrations first. Load Optimizer consumes
  their entities; it does not connect directly to your supplier or appliance.
- Identify a numeric power sensor in **W** and preferably a cumulative energy
  sensor in **kWh**. A switch alone is not a power sensor.
- Check the [compatibility guide](compatibility.md) before planning device control.

Open **HACS**, search for **Load Optimizer** in the default catalogue and
download the integration. If it is not listed in your catalogue, add
`https://github.com/stevesherry123/load-optimizer-home-assistant` through
**Custom repositories** with category **Integration** as a fallback, then download it.
Restart Home Assistant and choose **Settings > Devices & services > Add
integration > Load Optimizer**. Downloading and configuring are separate steps.
Choose a stable release; prereleases are for opted-in testers.
Existing custom-repository users do not need to remove or recreate their
integration when it becomes available in the default catalogue.

## One Appliance: Learning And Recommendations

| Source | What you need it for |
| --- | --- |
| Live power (W) | Required to detect and learn a cycle. Choose a sensor that changes when the appliance runs. |
| Future tariff rates | Required for priced recommendations. Learning can begin before you configure rates. |
| Cumulative energy (kWh) | Optional cross-check for cycle energy. If you omit it, remove the `energy_sensor` line below. |
| Active programme and operation state | Optional for basic learning. An active programme sensor separates models by programme. An operation-state sensor can improve completion detection. |
| Dishwasher control entities | Required only for optional native remote starts. Follow the [dishwasher control guide](dishwasher-control.md). |

### Choose an example for a new hub

| What you want to learn | Instances YAML | What to replace |
| --- | --- | --- |
| One washing machine | [Single appliance](examples/learned-appliance.yaml) | Power and optional energy sensors |
| A dishwasher with named programmes | [Home Connect](examples/home-connect-dishwasher.yaml) | Appliance sensors and the exact programme name |
| Both in one hub | [Two appliances](examples/two-appliances.yaml) | Dishwasher sources for ID 1 and washing machine power for ID 2 |

Reserve ID 1 for the dishwasher if you intend to enable native control later.
The two-appliance example uses power alone for the washing machine. After
one cycle on each machine, check each device's own run count and programme.
The dishwasher should learn `Eco50` if that was the programme used, and the
washing machine should learn `Default`. Neither example requests a start.

### Configure a single washing machine

1. Choose load type `learned_appliance`. Create just one learned-appliance hub;
   later appliances belong in its list, not in additional hubs.
2. Paste the following **whole list** into **Instances YAML**. Replace the two
   sensor IDs with your own. Do not paste `instances_yaml: |` around this list.

```yaml
- id: "1"
  name: Washing Machine
  power_sensor: sensor.washing_machine_power
  energy_sensor: sensor.washing_machine_energy
  program_policies:
    - program: Default
      classification: preferred
      enabled: true
      allow_normal_recommendation: true
      allow_negative_price_run: false
```

The same tested example is available as
[`examples/learned-appliance.yaml`](examples/learned-appliance.yaml).

Without a programme sensor, completed cycles learn under `Default`. The explicit
policy above permits **recommendations**, not remote starting. Without an
eligible policy the appliance can learn successfully but costing reports
`no_eligible_programs`; more cycles alone will not resolve that state.

If your appliance reports its actual programme, add `program_sensor` and create a
policy for each exact name shown in the integration's Programme Catalogue, such
as `Eco50`. Do not keep only the `Default` policy when learning named programmes.
Different programmes should have separate learned profiles, not invented names
for otherwise identical runs.

### Edit a programme after setup

Open **Settings → Devices & services → Load Optimizer → Configure → Programme
policies**. Choose the appliance ID and programme. The list includes configured
names and programmes reported by the current sensor or learned on matching
sources. If a name is missing, check the sensors in **Appliances and tariff**.

New entries start disabled. To include one in normal recommendations, enable
the policy and allow normal recommendations. Lower preference ranks are preferred.
Leave extra runs off unless you want this programme considered for free or
negative prices. These choices affect which programmes an already enabled
controller can select. They do not activate the controller.

Review the previous and proposed values before submitting. Close the flow to
cancel. Programme edits preserve YAML comments. Use the YAML editor to change costs and cooldowns.
Wait until all captures and queued starts have finished before saving.

## Tariff And Benchmark Fields

| Field | What to enter |
| --- | --- |
| Tariff entity | An entity whose attributes contain future prices, not just the current price. Leave blank when using the additional-entities list instead. |
| Additional tariff entities | For BottlecapDave Octopus, your current-day and next-day **rates event entities**, separated by a comma. Do not copy another household's meter IDs. |
| Tariff price unit | `gbp_per_kwh` for Octopus `value_inc_vat` values such as `0.25`; `p_per_kwh` for values such as `25`. Both represent 25 p/kWh. |
| Tariff timezone | `Europe/London` for UK tariffs, regardless of where you view the dashboard. |
| Ofgem electricity region | Match the tariff's electricity distribution region. Agile suffix `-D` uses Merseyside and Northern Wales; `-G` uses North Western England. |
| Price-cap payment method | Your payment method, such as direct debit. The benchmark is a comparison, not a ceiling on Agile prices. |
| Green / blocked window entities | Optional calendars. Leave blank unless you have the corresponding entities and want these constraints. |

Leave refresh timing, cost-search and publishing settings at their defaults
initially. Change them later through the Configure cog. Today's rates can be
usable before tomorrow's arrive; a candidate needs complete prices through its
finish time.

The appliance form checks YAML, distinct positive numeric IDs, entity-ID syntax,
programme policies and numeric/scheduling settings before saving. A review screen
shows source availability and W/kWh warnings; submit that review to save, or
cancel to leave settings unchanged. Unavailable sources do not prevent setup.
Quoted policy flags such as `"false"`, duplicate keys and YAML aliases are not
accepted. Use `true`/`false` without quotes. Legacy wrapped options are still
supported, but reset instructions must be removed from an ordinary setup/edit.

The review is not proof of complete future prices or correct price-unit
selection. For kW or Wh sources, supply correctly converted W/kWh sensors rather
than relabeling their units. Saving changed options reloads the runtime: finish
active appliance captures first. A known active capture or queued start blocks
the save until it finishes or you explicitly cancel the request.
See [troubleshooting](troubleshooting.md).

## Confirm Your First Result

After saving, run one complete cycle using the appliance controls. Check that
the appliance cycle state changes to **running** and returns to **idle**, then
check **Last measured cycle** or the last-finish and total-run sensors for a
new completion. If the learning count stays the same, inspect **Last Discarded
Cycle** for the reason before running another test.

For appliance ID `1`, inspect these entities in **Developer tools > States** or
on the [small starter dashboard](dashboard.md#start-with-one-appliance):

| Milestone | Expected result |
| --- | --- |
| Sources connected | `sensor.load_optimizer_1_power` and `_energy` reflect your source sensors. |
| Appliance used normally | `_cycle_state` becomes `running`, then returns to `idle`. |
| Complete cycle learned | `_total_runs` increases by one and `_learned_programs` includes `Default` or the actual programme. |
| Costing available | `_cost_status` becomes `ready`; `_recommended_program`, `_cheapest_start` and `_cheapest_cost` show a priced candidate. |
| Safe default | Native orchestration remains inactive (`shadow`) and both automatic-mode switches remain off. Nothing is started by this guide. |

Suffixes share the `sensor.load_optimizer_1` prefix. Short firmware updates or
interrupted captures may be rejected rather than learned. With power-only
completion detection, the default finish delay is **five low-power scans**, not
a fixed five-minute timer; at the default 60-second interval it is approximately
five minutes. Avoid restarting HA during a learning capture.

Confidence starts low and improves with repeatable completed cycles. It measures
the learned profile, not the probability of a successful remote start. A cost
recommendation is not a queued request. See the
[state explanations](troubleshooting.md#learning-and-recommendations).

Add appliances in **Configure > Appliances and tariff**, retaining existing IDs
so their learning and dashboard references remain associated correctly.

## Optional Next Steps

- [Add a dashboard](dashboard.md). The starter example uses standard cards and
  no charger or appliance-control buttons.
- [Configure a Home Connect dishwasher](dishwasher-control.md), including explicit
  activation and a separately opted-in supervised manual test.
- [Set up advisory EV planning](ev-charging.md). Battery capacity is currently
  supplied by an entity, not a numeric setup field.

## Existing Add-on Installation

Use the [migration guide](migration-addon-to-integration.md), not the empty-install
procedure. Importing a legacy database replaces the integration's learning state.
Do not import old data into an established installation without preserving its
current state. A new installation needs no database import, legacy helpers,
add-on, or migration preparation action.

For faults, follow [troubleshooting](troubleshooting.md) and share only reviewed,
redacted diagnostics. Never attach tokens, private backups or a full HA config.
