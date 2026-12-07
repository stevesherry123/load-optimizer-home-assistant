# How a dishwasher wash gets scheduled

A recommendation answers “When would this wash cost least?” A saved request
gives permission for one wash. Only a confirmed appliance start shows that
the dishwasher actually began running.

## From power readings to a quote

```mermaid
flowchart TD
    A[Power readings] --> B[Completed capture]
    B --> C{Accepted for learning?}
    C -->|Yes| D[Update programme profile]
    C -->|No| E[Record exclusion reason]
    D --> F[Compare eligible start times]
    G[Future prices] --> F
    F --> H[Estimated cost and time]
```

The profile records when energy is used. A low rate during a heating burst
can matter more than a low rate during drying. A rejected capture can leave
the previous learned cycle on the dashboard.

## One authorised overnight wash

With [native control](dishwasher-control.md) active, you can request one wash
explicitly. Alternatively, enable automatic scheduling to let a qualifying
door opening and closure authorise a wash. The default minimum opening is two
minutes. This diagram covers normal washes. Extra runs have [separate rules](operating-costs.md).

### Choosing a time

```mermaid
flowchart TD
    A[One wash authorised] --> B{Window expired?}
    B -->|Yes| C[End permission]
    B -->|No| D{Prices and search cover the wash?}
    D -->|No| E[Wait and reassess]
    D -->|Yes| F{Any eligible wash fits fully?}
    F -->|Yes| G[Choose cheapest full fit]
    F -->|No| H{Allowed late finish?}
    H -->|No| E
    H -->|Yes| I[Choose cheapest in-window start]
```

While waiting, the scheduler checks the same window again. Missing prices
trigger a notification. Permission expires if the window closes first.

### Checking the start

```mermaid
flowchart TD
    J[Planned start time] --> K{Still allowed and safe?}
    K -->|No| L[Withhold command]
    K -->|Yes| M[Send start command]
    M --> N{Running confirmed?}
    N -->|Yes| O[Monitor until completion]
    N -->|No| P[Check outcome and appliance]
```

**Example with the default 21:00–07:00 window.** A 05:00–06:45 wash at
18p takes priority over a 06:00–07:45 wash at 12p. If no eligible wash fits,
the 06:00 start can qualify when prices cover the full cycle and no hard
deadline or blocked period prevents it. A cheaper midday slot never qualifies.

If the door is open or its state is unknown at the first start check, the
request can wait for a confirmed closure and a newly priced start within
the original window. This does not extend permission or retry a command
sequence that already began.

## When electricity prices go negative

An extra run needs its own opt-in and an eligible programme. Suppose a run
earns 15p in electricity credits and costs 9p in detergent, water and wear.
That leaves 6p. A shorter run earning 4p after costs ranks below it because
the comparison uses benefit per run. A zero return does not qualify.

## How EV charging differs

A separate [EV entry](ev-charging.md) recommends charging slots without
operating a charger. For example, going from 40% to 60% in a 60 kWh battery
needs 12 kWh at the battery. At 90% efficiency, two hours at 5 kW deliver
9 kWh to the battery, leaving 3 kWh to go.

```mermaid
flowchart TD
    A[Valid inputs and available prices] --> B{Charging mode}
    B -->|Required| C[Choose cheapest useful slots before deadline]
    B -->|Opportunistic| D[Keep slots at or below the price ceiling]
    C --> E[Report selected slots and any shortfall]
    D --> E
    E --> F[Leave charging control to the user]
```

[Investigate a missed start](troubleshooting.md#missed-overnight-starts) ·
[Compare a finished wash with its quote](dashboard.md#compare-completed-washes)
