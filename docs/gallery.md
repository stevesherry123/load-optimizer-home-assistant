# Dashboard gallery

Choose a dashboard by the question you want to answer. The screenshots below
show individual cards from an existing Home Assistant dashboard using the
compact V2 layout. Your saved dashboard may have different cards or labels.

| I want to… | Start with |
| --- | --- |
| Check that one appliance is learning | [Starter dashboard](dashboard.md#start-with-one-appliance) |
| See plans, learning and controls together | [Packaged dashboard](dashboard.md#larger-dashboard-template) |
| Check an EV target and charging slots | [Advisory EV card](ev-charging.md#optional-plan-card) |
| Compare rates on a chart | [Price chart and optional dependencies](dashboard.md#current-price-colours) |

## Which start looks cheapest?

![Super60 estimated at 71.58p now, 51.17p within two hours and 31.06p overnight](images/comparison.jpg)

Here the overnight quote is **40.52p lower** than the immediate quote for
the same programme. Both are estimates. An unavailable option has no usable
quote and should never be counted as free.

## Will the dishwasher actually start?

![Next wash says no wash queued and explains the loading condition](images/next-wash.jpg)

In the same installation, **No wash queued** means the comparison above has
not booked a wash. This example is waiting for loading activity. Check the
[automatic mode requirements](dishwasher-control.md#opt-into-automatic-modes-separately)
before relying on door detection.

## Has the appliance been learning?

![Dishwasher idle at 2 W with 177 learned runs](images/dishwasher.jpg)

The dishwasher is idle. The count shows accumulated learning, so compare it
before and after a wash to verify a new capture. If it stays unchanged,
[check for an excluded cycle](troubleshooting.md#where-to-start).
For a completed scheduled wash, [compare the forecast and measurement](dashboard.md#compare-completed-washes).
