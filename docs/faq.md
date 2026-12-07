# Frequently asked questions

### Will installing Load Optimizer start anything?

No. Learning and recommendations work without remote control. To schedule a
compatible dishwasher, first [configure and test the controller](dishwasher-control.md).
EV plans leave switching to you or your own automation.

### Do I need Octopus Agile or an energy-monitoring plug?

A compatible future price feed can come from another supplier. Appliance
learning needs live power in watts, which can also come from a built-in
sensor. A cumulative kWh reading is optional. A switch alone cannot measure a wash.

### Why did it learn a wash without showing a price?

Check **Cost status**. For `no_eligible_programs`, match the programme policy
to the learned name, including capitalisation. Without a programme sensor use
`Default`. Also check prices extend through the proposed finish.
[Review the setup example](getting-started.md#one-appliance-learning-and-recommendations).

### Does a cheap start time mean my dishwasher is booked?

Check **Next wash** for a saved request. A recommendation alone gives no
permission to start. [Follow a request through the scheduler](how-it-works.md).

### Can a wash finish after 07:00?

Yes, with the default window, if no eligible cycle fits entirely and all hard
constraints still allow it. A new start at 07:00 is outside that window.

### Why did a negative price produce no extra run?

Extra runs require separate permission and a positive return across the entire
cycle. A 5p electricity credit with 8p in other costs still costs 3p.
[Check the cost calculation](operating-costs.md).

### Why is the forecast missing for a completed wash?

A manual wash can have a measurement without a matching confirmed optimizer
start. Earlier washes are not backfilled. [Inspect the comparison history](dashboard.md#compare-completed-washes)
before treating a missing figure as a forecasting error.

### How do I update without losing what it learned?

Keep the existing integration entry and appliance IDs. Update through HACS,
then restart Home Assistant between cycles. If you maintain a dashboard copied
from a template, review changes separately before replacing your customisations.
