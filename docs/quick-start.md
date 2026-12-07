# Five-minute setup for one appliance

Allow about five minutes for configuration once your sensors are available.
The first recommendation also needs a complete wash and future prices.
This example leaves automatic starts off.

[See the setup fields and starter dashboard](setup-walkthrough.md) for an illustrated example.

**Choose IDs before your first wash.** If you plan to control a dishwasher,
reserve ID `1` for it. For a new hub with two appliances, use the
[two-appliance example](examples/two-appliances.yaml) in step 3 instead.
If ID `1` is already in use, keep it assigned to its original appliance.

1. **Find your sensors.** In **Developer tools > States**, find the appliance's
   live power in W and optionally cumulative energy in kWh. For a priced
   recommendation, find the tariff entity with future intervals.
2. **Install.** In HACS, download the stable **Load Optimizer** integration
   and restart Home Assistant. Open **Settings > Devices & services > Add
   integration > Load Optimizer**. Already have a learned-appliance hub?
   Edit it through **Configure > Appliances and tariff** and keep existing IDs.
3. **Choose one example.** Select `learned_appliance` for a new hub. Paste the
   [washing machine example](examples/learned-appliance.yaml) into **Instances YAML**.
   Replace both sensor IDs. For a dishwasher without a programme sensor, change
   the name to Dishwasher and use its plug sensors. With power alone, remove
   the entire `energy_sensor` line. If adding to an existing list, append the
   item with an unused ID. Native dishwasher control requires ID `1`.
4. **Set prices.** For Octopus Agile using BottlecapDave, put today's and
   tomorrow's rates event entities in **Additional tariff entities**, separated
   by a comma. Leave **Tariff entity** blank and use `gbp_per_kwh` for
   `value_inc_vat` in pounds. For a single compatible feed in pence, use
   **Tariff entity** and `p_per_kwh`. [Check the units](getting-started.md#tariff-and-benchmark-fields).
5. **Review and save.** Resolve source or unit warnings. Run a normal wash
   from the appliance and let it finish. Check that **Total runs** increases
   and **Cost status** becomes `ready`. Expect a suggested time and price.
   You still decide whether to start the next wash.

If a count or price is missing, [check each milestone](getting-started.md#confirm-your-first-result).
For a dishwasher that reports named programmes, follow the
[programme policy example](getting-started.md#one-appliance-learning-and-recommendations)
before enabling any controls.
