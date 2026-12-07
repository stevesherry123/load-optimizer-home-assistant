# From installation to your first priced wash

The Marketplace, load type and settings screenshots come from Home Assistant.
The two illustrated examples use fictional sensor IDs and values.

## 1. Find the right setup screen

Look for the lightning icon and the **Integration** label. Depending on your
Home Assistant version, the community catalogue may appear as **Marketplace**.

![Load Optimizer integration in Marketplace](images/marketplace.jpg)

| Where you are | What to do |
| --- | --- |
| HACS | Search for **Load Optimizer**, download the stable integration and restart Home Assistant. |
| Settings → Devices & services | Choose **Add integration → Load Optimizer**. For an existing appliance hub, use **Configure → Appliances and tariff** instead. |
| Load type | Choose `learned_appliance` for appliance learning. EV planning uses a separate entry. |

![Set up Load Optimizer with learned_appliance selected](images/load-type.jpg)

For a new appliance hub, keep `learned_appliance` selected and press **Submit**
to reach the appliance form. For [EV planning](ev-charging.md), choose
`ev_charging` in its own entry.

### Already have an appliance hub?

Open the cog beside that hub and choose **Appliances and tariff**. Use
**Dishwasher control (optional)** only when you are ready to configure
[remote starts](dishwasher-control.md). You can learn a wash without it.

![Load Optimizer settings showing Appliances and tariff and optional dishwasher control](images/settings.jpg)

## 2. Connect your sensors

![Setup example with a power sensor and a tariff of 25 pence per kWh](images/setup-example.svg)

Start with the [complete example list](getting-started.md#choose-an-example-for-a-new-hub).
Paste it into **Instances YAML** and replace the sensor IDs. The illustration
shows only a summary. When editing an existing hub, the field is called
**Appliance definitions**. Preserve the other appliances and their IDs.

Check **Tariff price unit**. For a feed reporting 0.25 pounds per kWh, select `gbp_per_kwh`. If the same
price appears as 25 pence, choose `p_per_kwh`. Check the source attributes
for future prices. [Octopus users can supply two rates events](getting-started.md#tariff-and-benchmark-fields).

## 3. Review before saving

On **Review appliance configuration**, check the appliance count, programme
policies and tariff sources. If a source is unavailable, confirm its ID and
unit in **Developer tools → States**. Submit to save. For a first test, leave
remote control disabled and run a wash using the appliance's own controls.

## 4. Read your first result

![Example learning and recommendation cards after a completed wash](images/starter-example.svg)

[Install the starter dashboard](dashboard.md#start-with-one-appliance) in
a new dashboard. **Total runs** should increase after a complete capture.
When **Cost status** becomes **ready**, check the suggested programme, time
and price. The suggested start is advisory. No wash has been authorised.

[See real dashboard cards](gallery.md) for a comparison of estimated costs and queue status.

If learning succeeds without a price, check [policy and tariff coverage](troubleshooting.md#where-to-start).
If a named programme appears instead of Default, use its exact name in the policy.
