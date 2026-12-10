# Changelog

## 1.11.2

- Track forecast accuracy by programme for all learned appliances. Report
  sample counts and errors separately for duration, energy and electricity cost.
- Count excluded, unquoted and incomplete comparisons separately. Retain the
  first matched energy comparison using five usable minute profiles.
- Record available Bosch option feedback at quotation and capture without
  changing scheduling, automatic permissions or forecast calculations.
- Tracking begins after upgrade. No configuration changes are required.

## 1.11.1

- Match completed washes to the same scan before individual sensors refresh.
- Recover the latest missing measurement only when retained evidence matches.
  Preserve the original forecast and leave missing historical costs unknown.
- Compare full-precision finish timestamps on the Last measured cycle card.

## 1.11.0

- Reconstruct electricity cost from new power captures and effective tariff
  intervals. Leave incomplete captures unpriced. Compare matched energy and
  electricity forecasts with measurements on the Last measured cycle card.
- Add Setup checks and Dishwasher timeline cards to the packaged and full
  dashboards. Distinguish start attempts from confirmed operation.
- Include bounded setup and scheduling evidence in learned-appliance diagnostics.
- Restart Home Assistant after updating. Existing dashboard copies need the
  updated cards. No appliance permissions or existing learned profiles change.

## 1.10.3

- Retain the original forecast and available measurements for up to 20 completed
  dishwasher cycles, including predicted electricity cost and energy.
- Preserve request context when an overnight window closes without a confirmed start.
- Explain when overnight search coverage will reach the next planning window and
  show the remaining shortfall when needed.
- Add a Markdown receipt to the offline electricity cost comparison tool and
  clarify sensor requirements and first-cycle verification in the setup guide.

## 1.10.2

- Reconcile energy counters that visibly reset to zero around local midnight.
  Report missing readings and unverified resets without replacing a valid
  power-based cycle measurement.
- Add a Last measured cycle card with measurement sources, meter availability
  and a notice when a newer capture was excluded from learning.

## 1.10.1

- Add a standalone Python tool to compare a saved cycle quote with electricity
  cost reconstructed from captured power and tariff intervals.

- Recover a missing active programme from the matching confirmed native start,
  with bounded capture/start timing and persisted identity evidence. Never use
  the selected programme or an old/failed start to label an unrelated wash.
- Retain unidentified or conflicting captures for review without adding them to
  a programme model. Appliances without a programme sensor retain Default learning.
- Recover the retained unknown-programme capture from Default only when its exact
  completed native start and complete Default history can be verified, allowing
  at most 30 seconds of HA publication delay at both capture boundaries. Preserve
  original records, raw power readings and total runs; repeat scans are idempotent.

## 1.10.0

- Retain energy-preserving elapsed-minute profiles from complete, finite power
  captures. Reject interrupted, missing, duplicate, long-gap or incompatible
  samples without inventing power between missing readings. Retain raw counter
  deltas, capture timestamps and explicitly exposed supported programme options.
- Use five compatible minute profiles from the same recent prediction cohort for
  cost comparisons and negative-window checks. Align cumulative energy to the
  predicted duration, conserving total energy and retaining short heater pulses.
- Preserve lifetime statistics and run counts. Recover only an exact retained
  full capture on upgrade; older twenty-point profiles remain an explicit
  fallback until enough complete compatible captures have accumulated.
- Expose readable profile-readiness summaries and bounded step-profile charts.
  Costing retains every minute even when a display chart is downsampled.

## 1.9.0

- Predict duration, energy and power-profile timing from the latest five valid,
  dated completed runs of each programme; retain lifetime learning unchanged
  and use it as the fallback when recent evidence is insufficient. Expose the
  prediction basis, sample count and observed recent ranges separately.
- Use the same prediction for cost ranking, running finish estimates and calendar
  search tails. Observed ranges are not guaranteed deadline bounds.
- Accept current official Ofgem single-rate titles without a comma; continue
  excluding gas and multi-rate tables and selecting by effective date.
- Serialize benchmark refreshes, persist exponential failure backoff (15 minutes
  to six hours), retain applicable cached values as stale and never present an
  expired benchmark as current. Log the first failure and recovery with bounded
  diagnostics instead of repeating a warning on every scan.

## 1.8.1

- Identify the first unpriced point, next priced interval, overlapping/invalid
  intervals and missing cycle tails in overnight coverage diagnostics. Preserve
  a detached, bounded coverage record with each notified scheduling wait.
- Keep eligibility, deadline handling, price checks and retry limits unchanged;
  these records explain a future interruption rather than reconstructing old data.
- Add read-only chronological estimation replay and timezone-aware holdout tests.
  No live estimator recalibration or learning-history rewrite is included.


## 1.8.0

- Publish shareable original and compact V2 dashboard templates with current
  saved decision prices, generator parity and restore instructions. Existing
  household dashboards are independent saved copies and are not overwritten.
- Add advisory required/opportunistic EV modes. Required plans recommend useful
  available charging and show shortfall; opportunistic plans obey an inclusive
  price ceiling (default 0 p/kWh). No charger commands or control entities are added.
- Expose the advisory result through an explicit status-field allowlist, preserving
  restrictions on private coordinator data and nested source metadata.
- Ready to Charge now includes useful partial plans; use target_reachable to
  check whether the target is expected to be reached. Review external automations
  relying on the former complete-plan signal before upgrading.


## 1.7.0

- Publish the consolidated dishwasher scheduling and costs feature from main.
- Authorise one overnight wash within a saved start window, retain permission
  through missing prices, and notify when planning needs attention. Prefer a
  complete fit; if none fits, choose the cheapest eligible in-window start and
  clearly report its later finish. Existing windows and opt-ins are preserved.
- Apply travel deadlines consistently in planning and execution. Preserve
  applicable deadlines across reloads and require fresh permission after expiry.
- Confirm programme selection before Start, retain durable command reservations,
  and prevent cancellation, shutdown or uncertain restart from causing duplicates.
- Rank optional extra runs by strictly positive net benefit per run, including
  configured operating costs. Normal requested washes remain eligible at a cost.
- Show readable controls, readiness, saved recommendation prices and bounded
  tariff evidence; record the executing build and restrict general status details.
- Combine package/publication verification and complete isolated acceptance on
  HA 2026.10.2 and 2026.11.1. Minimum supported HA is 2026.10.2.
- Estimates remain learned predictions, not billed costs or guaranteed finish
  times. Recent observed cycles have exceeded their forecasts; recalibration is
  separate work. Tariff analysis/import and manual AI summaries remain optional
  experimental features. New automatic EV charging control is not included.

## 1.7.0-beta.12

- Align expired travel-deadline handling between planning and final start checks.
  Preserve applicable request deadlines through expiry, helper edits and restart.
- Keep bounded permission after a scheduling-constraint rejection before any
  device command; require a fresh plan and never restore uncertain command-stage starts.
- Add a read-only owner deployment check for the actual Marketplace provider,
  loaded manifest, beta channel, installed version and default update target.
- Record the running build version with each execution snapshot so physical
  acceptance can be attributed to the code that attempted the wash.
- Preserve the trial's saved tariff evidence and existing scheduling/cost work.
  Power-model recalibration is not included in this prerelease candidate.

## Previously unreleased dishwasher work

- Add required and opportunistic advisory EV modes. Existing entries default to
  required; opportunistic charging stays at or below a configurable p/kWh ceiling.
- Recommend useful partial required charging with explicit projected SOC and
  energy shortfall. `ready_to_charge` now includes partial plans; target reachability
  is exposed separately. No charger-control entities or commands are added.
- Retain active partial tariff intervals, cap the last interval to needed energy,
  support binary connection sensors, reject unavailable cached tariffs and preserve
  EV identities across mode edits and reloads. Add a read-only EV plan card.
- Make the full and beta dashboards distinguish wash permission awaiting a plan,
  queued timing, unconfirmed starting and appliance-confirmed washing. Show the
  original window, expected late finish, cancellation and expiry clearly.
- Expose native overnight window settings and schedule/start-now/cancel controls
  in the dashboards. Label door-based scheduling and profitable extra runs as
  separate options; preserve their entity IDs and existing opt-ins.
- Publish household-facing readiness messages and persist readable scheduling
  event descriptions. Explicit wash permission no longer shows door-rule or
  automatic-mode prerequisites that do not apply to that request.
- Require strictly positive whole-cycle net benefit for opportunistic extra runs,
  using unrounded electricity and operating costs. Keep normal requested washing
  eligible when it costs money; zero-return free cycles no longer authorise extras.
- Rank profitable extra runs by net benefit per run, with programme priority as
  a tie-breaker. Revalidate live costs before automatic commands.
- Add separate consumables costs, preserve the legacy overhead alias, disclose
  unconfigured costs and show a full cycle-cost breakdown in both dashboards.
- Persist one-wash overnight permission independently of tariff recommendations;
  notify for missing prices and resume inside the original window when they return.
- Add native Overnight Start and Dishes Ready By time controls, with new defaults
  of 21:00–07:00 while retaining explicit YAML windows. Prefer complete cycle fits;
  otherwise allow a later finish while keeping the start inside the window.
- Keep normal washing ahead of opportunistic runs, permit explicit scheduling
  without door-based authorisation, and recheck full-cycle prices and window bounds
  before sending start commands. Cancellation and expiry prevent request revival.

## 1.7.0-beta.11

- Retain up to three distinct alternative programme estimates from the manual
  dishwasher request's scheduling mode. Show their original price windows in
  the optional beta dashboard without changing how programmes are selected.

## 1.7.0-beta.10

- Require one qualifying dishwasher door opening before normal automatic
  scheduling. Make the minimum duration configurable and clear readiness
  when cancelling a schedule.
- Provide optional Home Assistant scripts for scheduling, starting and
  cancelling dishwasher requests.
- Preserve the selected dishwasher programme's available cost estimate and
  original price window for manual requests. Show both in the beta dashboard's
  execution record without treating the estimate as a measured cost.

- Use one version-checked local/CI acceptance runner, report all independent
  failures in one run, and remove duplicate beta push/PR validation runs.
- Carry multiline appliance editing, visible optimisation values and migrated
  dishwasher reference defaults into the shared beta without experimental EV control.
- Allow clearing the optional primary tariff selector while retaining additional
  rate sources, without silently restoring the previous primary entity.
- Show optimisation horizons and intervals as numeric inputs with visible values
  and units. Prefill dishwasher control settings from migrated controller mappings
  when no explicit entry setting exists; opening the form does not enable control.
- Require Home Assistant 2026.10.2 and Octopus Energy 19.2.1 when Octopus sources
  are selected. Migrate saved Greener Nights/Saving Sessions references once at
  entry setup; use explicit Power Down calendars thereafter. Preserve Power Up,
  user calendars, appliance IDs, policies and learning. Remove per-scan fallback.
- Plot effective import prices in the full dashboard, including verified future
  Power Up zero-price intervals and manual price overrides. Preserve raw tariff
  history, exact event boundaries, missing-rate gaps and the 24/48-hour layout.
- Explain a dishwasher's native delayed-start timer separately from an active
  learning capture or queued optimizer request, without changing either request.
- Show automatic-only programme cooldown dates and readable pricing/source
  blockers in both dashboard templates. Keep manual-start safety checks intact.
- Refresh publication guidance and record the outstanding beta acceptance gates.

## 1.7.0-beta.9

- Add explicit free-electricity calendar sources for learned-appliance pricing:
  Power Up event intervals override effective rates to zero without modifying
  contracted history or filling tariff gaps. Revalidate at automatic start;
  Power Down remains a no-run constraint.
- Distinguish Bosch delayed starts from washing. Exclude standby captures from
  learning and protect native manual timers from optimiser start commands.

- Replace optional AI prose with structured selection of verified finding IDs.
  Render all dates, prices, coverage and finding text locally; the provider can
  only choose which available findings to highlight and their order.
- Reject unknown, contradictory, duplicate, oversized or malformed selections
  and additional provider fields. Always show partial-coverage and historical
  warm-up notices; preserve manual-only generation and stale-result protection.
- Validate with 440 unit tests and one real structured-provider replay using
  genuine published tariff data. Natural upstream revision observation and
  repeated free-price execution remain separate acceptance items.

## 1.7.0-beta.8

- Analyse contiguous published next-day rates through the evening peak without
  requiring the unpublished trailing hours. Explicitly label partial coverage.
- Compare historical prices over matching hours with duration-aware DST handling;
  retain strict complete-day history storage and import validation.
- Allow explicitly requested AI summaries of usable partial forecasts; invalidate
  old summaries when coverage or prices change, including during generation.
- Reject unavailable cached sources and unhealthy storage for narrative readiness.
- Add partial-forecast, source-health, DST and real Home Assistant service tests.
  Validated with 418 unit tests and minimum-version Home Assistant acceptance.

## 1.7.0-beta.7

- Consolidate testing into one `beta/next` branch; preserve existing release tags
  and keep stable v1.5.7 separate.
- Wait for whole-night tariff coverage before reserving automatic overnight
  washes. Follow revised overnight recommendations until two minutes before the
  saved start, preserving manual requests, active washes and reservations.
- Record replanning and explain missing prices or a short overnight search.

- Fix repeated free/negative-price scheduling between candidate grid points;
  prefer an immediately usable permitted programme over a future opportunity.
  Keep normal rounding, full-cycle pricing, no-run checks and explicit opt-ins.
- Keep the 30-minute automatic request interval without reserving an overnight
  request during that retry wait. Explain negative-mode waits, limits, confidence
  and retry eligibility using the matching programme rather than overnight data.
- Fail closed for finite negative-window limits when retained learned-cycle
  history cannot establish the count. Preserve explicit zero-as-unlimited policy
  and expose missing history without rewriting learning. Validate record shape,
  chronological coverage and finite positive runtimes before trusting history.
- Revalidate the exact requested programme against live prices, special-price
  helpers, permissions and caps immediately before automatic negative-price
  commands and fallbacks. Block stale fits after delays, price revisions or
  changed schedule bounds. Cover the current learned duration in calendar
  checks, without changing explicit manual starts or normal-request pricing.
- Fix the new-install guide's missing recommendation policy and add executable
  generic-appliance and Home Connect examples, with negative-price runs off.
- Separate fresh Home Connect activation from legacy migration; document current
  control-target limits, advisory EV inputs and common waiting states.
- Add a small standard-card dashboard example and recommend custom copies outside
  HACS-managed files. Add isolated real-HA onboarding and persistence checks.
- Add bounded shared YAML/JSON parsing and pre-save appliance validation;
  reject duplicate identities/keys/policies, invalid numbers, ambiguous permission
  flags and reset instructions in an ordinary appliance edit.
- Make previously saved textual false/unknown programme permissions fail closed
  at runtime rather than treating non-empty strings as an opt-in.
- Add a read-only source review before saving, including missing-source and W/kWh
  checks. Invalid or cancelled edits retain saved settings and learning. Preserve
  legacy wrapped options, zero-prefixed IDs and unquoted overnight times.
- Defer all learned-hub settings saves during known active captures or queued
  starts; retain submitted values and never cancel work just to apply an edit.
- Review comma-separated window sources individually rather than reporting the
  combined list as an unavailable entity.
- Do not treat missing, invalid or non-finite power as a low-power completion.
  Retain active captures without adding missing samples, expose source health,
  and exclude incomplete profiles from learning after a genuine end signal.
- Enforce configured no-run source availability in recommendation/readiness
  signals and fresh automatic command-time checks, including fallback commands.
  Distinguish valid empty feeds from failed reads and cover the full cycle.
- Preserve multi-source window configuration through validation and interpret
  all-day no-run calendars in Home Assistant's timezone. Manual cooldown
  overrides and existing appliance thresholds are unchanged.
- Extend calendar fetching and window filtering through the longest expected
  cycle after the search/forecast horizon. Include active capture elapsed time
  and restored startup models, without extending candidate start times or
  changing learning. Cover late no-run events and full green-window overlap.


## 1.7.0-beta.6

- Fix automatic free/negative-price starts between five-minute candidate
  boundaries. An eligible start now takes precedence over a better later slot,
  allowing additional permitted runs after each confirmed completion.
- Retain Negative programme opt-ins, per-programme/per-window run limits,
  normal-mode cooldowns, pricing coverage, deadlines and physical safety checks.
- Exercise the real planner and native controller together across negative,
  zero-price and positive windows with isolated appliance commands.

## 1.7.0-beta.5

- Carry all stable v1.5.7 security/privacy, storage and control-boundary fixes
  without promoting beta features or changing learning/history storage formats.
- Require an administrator for tariff re-analysis, history import/export and
  optional paid AI generation, including response-bearing actions on minimum HA.
- Extend real HA permission checks to all ten actions using synthetic providers;
  reject deeply nested history JSON without exposing request details.

## 1.7.0-beta.4

- Carry the validated stable v1.5.5 EV editor, retained settings, validation and
  entity labels into the history/import beta without changing either store.
- Extend real minimum-HA EV options/reload/restart acceptance to include the
  beta's additional read-only tariff-analysis entities and devices.
- Support registered hub links on both minimum and current Home Assistant for
  tariff-analysis devices as well as appliances. Stable submission uses v1.5.6;
  tariff history/import/AI are not promoted.

## 1.7.0-beta.3

- Carry the v1.5.4 unavailable-confidence startup fix into the tariff beta.
  Learning and tariff-history stores are unchanged.

## 1.7.0-beta.2

- Carry the stable v1.5.3 scheduling diagnostics and MixedLoad/manual cooldown
  fixes into the tariff-intelligence beta without removing history, import or AI
  functionality. Preserve learned profiles, tariff history and selected controls.

## 1.7.0-beta.1

- Add portable JSON history import with atomic validation, dry-run default,
  90-day default retention and explicit protection for live-captured history.
- Add optional manually requested Home Assistant AI Task narrative summaries.
  Only compact analysis is sent; stale text is hidden and provider failures
  cannot change deterministic analysis or scheduling.
- Installed on the owner's Home Assistant for controlled beta testing; stable
  users remain on v1.5.0. The approved exact-tariff backfill is independently
  verified; the mismatching legacy cache was preserved and not imported.
- Verified a post-import restart and live downgrade/re-upgrade with all 90
  imported days, their provenance and appliance learning counts preserved.
  Actual AI provider testing remains gated on complete next-day prices.
- Require matching tariff-source metadata for imports; reject unverified or
  mismatched exports even when overwrite is requested.
- Isolate provenance-aware history in schema-2 storage, copy existing history
  without changing the old store, and preserve imported history across rollback.
- Add an explicit legacy dt/r cache adapter, gated by verified tariff identity
  matching the live rate entities, with off-thread parsing and gap/DST checks.

## 1.6.0-beta.3

- Use the midpoint median for equally weighted even-length tariff datasets.

## 1.6.0-beta.2

- Add explicit read-only tariff re-analysis and portable history-export actions.
- Export only completed history with timezone and price-unit metadata.

## 1.6.0-beta.1

- Add source-scoped tariff history in independent integration storage, retaining
  complete local days for 365 days with revision detection and deduplication.
- Add a Tariff Intelligence device with tomorrow average/classification,
  volatility, evening peak, shape comparison and cheapest one-to-four-hour starts.
- Historical comparisons require 14 complete recent days; missing next-day data
  remains explicitly waiting rather than producing a definitive classification.
- Recalculate on rate publication as well as the normal coordinator interval.
- Appliance profile costing and learning data are unchanged.

## 1.5.10-beta.2

- Verify the selected dishwasher programme before Start and limit general status
  attributes to summary fields. These fixes are retained in the consolidated beta.

## 1.5.10-beta.1

- Persist start reservations and prevent restart or late completion from dispatching
  duplicate starts. These safeguards are retained in the consolidated beta.

## 1.5.9

- Run appliance calculations in a serialized executor worker. Keep HA reads on
  its event loop, buffer entity publications, queue notifications thread-safely,
  and finish saving cancelled scans before releasing the memory-import lock.
- Replace unregistered migration/recovery status states with persistent
  notifications and actionable service errors. No learning data is removed.
- Preserve template entities and native alternative IDs during migration; raise
  a repair issue until the user removes obsolete package sensors, then reclaim
  free IDs on reload without modifying another integration's registry entries.
- Align the optional full price chart's labels, tooltips, day bounds, Ofgem line
  and Now marker to the configured tariff timezone regardless of browser/profile
  timezone. Handle 23/25-hour UK days and select 24/48h by tariff calendar days.
- Narrow stable patch based on v1.5.8, without experimental EV control.

## 1.5.8

- Resolve the tariff timezone asynchronously during entry setup and reuse its
  tzinfo for Ofgem date selection, cache freshness and effective UTC boundaries.
- Move timezone-bearing EV validation, tariff parsing and ready-by conversion
  into executor jobs; use HA's resolved local timezone for native scheduling.
- Pre-resolve and retain appliance timezone objects before legacy scans, avoiding
  cold timezone-database reads in their synchronous calculation helpers.
- Add cold-timezone, local-midnight and DST regression coverage. Stable patch
  based on v1.5.7; no beta or experimental EV control features are included.

## 1.5.7

- Restrict learning import, recovery and orchestration handover actions to Home
  Assistant administrators. Trusted system automations retain HA's normal access.
- Replace diagnostic configuration dumps with allowlisted health summaries;
  omit names, raw YAML, entity/device identifiers, schedules and arbitrary text.
- Bound and validate imported learning JSON, reject non-finite/deep/malformed
  data, serialize imports with scans, and preserve memory if storage fails.
  Active captures and queued requests must finish or be cancelled first.
- Redact common credentials embedded in event messages and exception values.
- Remove the retired add-on web server, standalone runner and HTTP fallback.
- Bound external Ofgem lookups, allow only trusted HTTPS source hosts and
  redirects, retain TLS verification, and limit decompressed response size.
- Reject unsafe planner intervals, excessive search horizons and invalid prices.
  Bound EV candidate generation and reject non-finite vehicle inputs.
- Block starts when the door state is unknown; cancel in-flight native commands
  and queued requests before returning ownership to legacy automations.
- Pin validation actions, grant only read access, and add mandatory security,
  credential-history and real Home Assistant permission/privacy checks.
- Document security reporting, data handling and the static review scope.

## 1.5.6

- Support both older identifier-based and current scoped device registries when
  linking appliance/orchestration devices to an already registered hub.
- Verify actual appliance device registration on minimum Home Assistant, not
  only module imports or EV entries. Preserve identifiers and registered IDs.

## 1.5.5

- Add EV options editing for tariff and battery references, charge power,
  efficiency, target, slot length and deadline, plus regional benchmark settings.
- Preserve the config entry and entity identities and unrelated options; support
  clearing optional references. Charger control remains advisory and opt-in.
- Keep this independently tested EV slice separate from the unpromoted tariff
  history/analysis/import/AI betas.
- Fix Home Assistant form serialization for the optional deadline and report
  invalid local times, timezones, non-finite numbers and fractional slot lengths
  without changing saved options.
- Correct EV sensor names when Home Assistant's description name is unset;
  existing registered entity IDs are retained.
- Add real minimum-Home-Assistant setup, form serialization, options, reload and
  persisted restart acceptance to CI, alongside the existing unit suite.
- Include benchmark-aware current-price tile colours and the empty-forecast
  dashboard guard from main.
- Acceptance used isolated minimum-version Home Assistant, actual browser save
  and validation, and stable rollback/re-upgrade with unchanged EV identities.

## 1.5.5-beta.1

- Publish the separately validated EV options slice before stable promotion.

## 1.5.4

- Handle missing, null and invalid confidence thresholds while tariff/appliance
  entities are still starting. Scheduling diagnostics must not prevent setup,
  future scans or live programme discovery.
- Exercise startup with unavailable inputs followed by live capability recovery.

## 1.5.3

- Keep a pending overnight wash when a manufacturer firmware update produces a
  short, rejected power capture; do not mark that capture as a completed wash.
- Reset the loaded-door flag on a reported Bosch wash start, not any power spike.
- Explain automatic scheduling separately from recommendations, including an
  already-reserved night, confidence, safety checks and next eligibility.
- Retain a bounded scheduling-event history across restarts, and add an
  Automatic Scheduling explanation to both supported dashboard templates.
- Refresh the manual programme dropdown from the appliance instead of the old
  migration snapshot, including MixedLoad and programmes added by firmware.
- Keep automatic cooldowns intact while explicit manual starts use their own
  programme duration, not an unrelated or delayed recommendation's finish time.
- Allow explicitly selected manual starts without a ready recommendation;
  retain physical safety checks, including an already-running appliance.
- Expose selected-programme buttons in the public dashboard and correct the
  rich dashboard's engine buttons to call the native button service.
- A real post-upgrade wash remains the final live cycle/learning acceptance
  check; regression tests exercise appliance commands with isolated mocks.

## 1.5.1

- Prepare the stable publication line without promoting the tariff-intelligence
  development branches.
- Correct minimum Home Assistant to 2024.12 and add real minimum-version import CI.
- Prevent multiple learned-appliance hubs from sharing and overwriting one store;
  existing entries and entity IDs are not migrated or renamed.
- Add a new-installation guide, honest dashboard limitations, contribution rules
  and a HACS catalogue submission checklist.

## 1.5.0

- Promote the verified regional Ofgem benchmark and 24/48-hour tariff dashboard.
- Keep tariff time consistent while travelling; show the current-time marker.
- Place Automation Capabilities at the bottom of the Dishwasher dashboard.
- Broader historical tariff analysis remains separate beta development.

## 1.5.0-beta.6

- Add a vertical Now marker to the main tariff chart, refreshed every minute
  and aligned with tariff time when viewed from another timezone.

## 1.5.0-beta.5

- Make the Ofgem benchmark a prominent dashed line instead of allowing the
  chart-wide stroke style to override it.
- Move Automation Capabilities to the bottom of the Dishwasher dashboard.

## 1.5.0-beta.4

- Keep tariff-day chart bounds and labels aligned to the configured tariff
  timezone when the dashboard is viewed from another timezone.
- Hide the browser-local "now" marker when chart timestamps are transformed.

## 1.5.0-beta.3

- Anchor the 24-hour tariff graph to the tariff day so unavailable tomorrow
  rates no longer leave most of the chart blank.
- Draw the Ofgem benchmark across the tariff source's exact published window.

## 1.5.0-beta.2

- Fix the Ofgem benchmark entity ID used by the packaged dashboards so it
  matches the native Home Assistant entity registered by the integration.

## 1.5.0-beta.1

- Add a daily cached Ofgem default-tariff electricity benchmark with validated
  effective dates, regional selection, payment method, and stale-cache status.
- Add an Ofgem comparison tile and price line to the compact 24/48-hour tariff
  dashboard without changing the dynamic tariff's meaning.
- Restore the Lab dashboard's Automation Capabilities presentation in both the
  full owner dashboard and the standard public dashboard.
- Keep price-cap settings separate from optional dishwasher controls.

## 1.4.4

- Select a compact 24-hour tariff graph until tomorrow's rates are available, then automatically show the complete 48-hour horizon.
- Replace the dishwasher-only configuration cog with separate appliance/tariff, optimisation, publishing, and optional dishwasher-control sections.
- Preserve settings from every other section when one options section is saved.

## 1.4.3

- Restore the integration options dialog on current Home Assistant releases by
  using the config entry supplied through the options-flow API instead of
  assigning its now read-only property.

## 1.4.2

- Remove the obsolete standalone app mirror and retired recovery/orchestration
  packages so the HACS integration is the only distributed runtime.
- Run the full unit suite against the exact learned-appliance engine packaged
  inside the integration.
- Make tariff and cost-forecast charts use the configured tariff timezone and
  a rolling future window, avoiding browser-timezone clipping while travelling.
- Keep the main tariff chart focused on the next 24 hours so a current-day-only
  tariff does not leave most of the chart empty before tomorrow's rates arrive.
- Remove the dashboard dependency on the retired tomorrow-rates helper.
- Report leftover recovery helpers in downloaded integration diagnostics.
- Declare the integration as config-entry-only and refresh validation workflows
  for current Home Assistant, HACS, and GitHub runner requirements.

## 1.4.1

- Fix Home Assistant 2026.10 device-registry lookup compatibility so native learned-appliance and orchestration entities register after restart.

## 1.4.0

- Promote the validated native orchestration, entity handover, dashboard,
  cooldown-confidence, cycle-completion, and Octopus calendar migration.

## 1.4.0-beta.10

- rename the registered native status sensors to the freed package-era entity
  IDs after platform setup, completing dashboard and automation continuity

## 1.4.0-beta.9

- remove the dormant template state alongside its entity-registry entry so the
  native sensor can claim the original entity ID during the same startup

## 1.4.0-beta.8

- treat Home Assistant-restored unavailable template entities as dormant during
  the post-retirement native entity ID handover

## 1.4.0-beta.7

- reclaim dormant package template entity IDs after the YAML package is retired
  while preserving safe package and integration coexistence before retirement

## 1.4.0-beta.6

- transfer package-era readiness entity IDs to their native registered entities
- normalize retired Octopus calendar entities inside per-appliance YAML as well as global options

## 1.4.0-beta.5

- Replace the deprecated identifier-based `via_device` relationship with the
  registered hub device ID used by Home Assistant 2026.10 and later.

## 1.4.0-beta.4

- Permit the established 20% model-confidence floor only when cooldown rotation
  leaves the selected automatic recommendation below the normal threshold.
- Confirm cycle completion from the reliable `running` to `idle` transition and
  return native execution state to idle even when Home Connect already reports
  `Ready` instead of retaining `Finished`.
- Retire execution-only entities from passive appliance devices and remove their
  stale entity-registry entries on upgrade.
- Ignore the discontinued BottlecapDave Greener Nights calendar reference while
  continuing to derive free and negative-price runs directly from tariff data.
- Prefer BottlecapDave's replacement Power Down calendar when a configured
  legacy Saving Sessions calendar has a corresponding replacement entity.
- Display the current import price with a standard Home Assistant tile instead
  of an ApexCharts hidden-series header that could show `N/A`.

## 1.4.0-beta.3

- Allow fresh installations with complete Bosch options to activate native
  orchestration without requiring a legacy migration snapshot.
- Replace an unavailable migrated special-price label with a useful default.

## 1.4.0-beta.2

- Preserve the package controller's fault-tolerant Home Connect fallback
  sequence when an earlier appliance control entity rejects a command.
- Evaluate the automatic overnight request window in Home Assistant's configured
  timezone.

## 1.4.0-beta.1

- Replace the dishwasher package controls, readiness templates, request queue,
  safety gates, and Bosch start sequence with native integration entities and
  persisted orchestration.
- Preserve captured helper values and provide a reversible handover that
  disables or re-enables the legacy package automations without deleting them.
- Add Bosch entity configuration to the integration options flow.
- Update bundled dashboards to use native buttons, switches, selectors, and
  special-price controls.

## 1.4.0-alpha.1

- Add a non-destructive dishwasher orchestration migration snapshot.
- Inventory package-owned helpers and automations plus external travel-deadline
  dependants before native controls take ownership.
- Publish migration readiness while explicitly preventing premature package
  removal or automation shutdown.

## 1.3.0

- Register learned-appliance outputs as native Home Assistant entities while
  preserving existing entity IDs, automations, history, and dashboards.
- Group learned entities under the optimizer hub and one device per appliance.
- Replace legacy add-on recovery with integration reload recovery.
- Bundle a public HACS dashboard, brand icon, and compact diagnostics.
- Allow safe removal of empty integration devices left by configuration changes.

## 1.3.0-beta.2

- Keep integration-wide learned-appliance sensors on the optimizer hub device
  instead of treating their name suffixes as appliance IDs.

## 1.3.0-beta.1

- Register learned-appliance outputs as native Home Assistant sensor entities
  while preserving their existing entity IDs.
- Create one integration device per configured learned appliance.
- Replace add-on restart recovery with config-entry reload recovery.
- Bundle an optional standard-card Home Assistant dashboard.
- Add a HACS brand icon and publication-readiness checks.

## 1.2.0

- Retire the legacy Home Assistant add-on distribution after successful config
  and learning-database migration into the HACS integration.
- Remove add-on-store metadata and container packaging while retaining the
  compatibility engine, migration service, tests, dashboards, and history.
- Document the integration as the sole supported installation path.

## 1.1.4

- Parse timezone-aware datetime objects used by Octopus Energy rate attributes inside Home Assistant.
- Preserve ISO timestamp support for REST and add regression coverage for the live in-process tariff shape.

## 1.1.3

- Accept Home Assistant immutable mapping rows within Octopus Energy structured rate sequences.
- Add regression coverage for the exact tuple-of-read-only-mappings tariff shape used at runtime.

## 1.1.2

- Fix tariff parsing when Home Assistant exposes Octopus structured rate
  attributes as tuple-like sequences inside the in-process state machine.
- Keep the HACS compatibility runtime aligned with Octopus event entities whose
  `rates` attribute is readable through REST but not a literal Python list
  inside Home Assistant.

## 1.1.1

- Fix HACS integration migration setup when a full add-on options block, or an
  indented instance list, is pasted into the `Instances YAML` field.
- Reuse top-level add-on options found in that pasted block when the matching
  integration fields were left blank.
- Label migrated learned-appliance devices as learned-appliance optimizers
  instead of EV charging optimizers.

## 1.1.0

- Add a learned-appliance compatibility runtime inside the HACS integration.
- Publish the existing legacy `sensor.load_optimizer_*` entity surface from the
  integration so dashboards and automations can continue using the same entity
  IDs during migration.
- Add `learned_appliance` as a config-flow load type alongside `ev_charging`.
- Add `load_optimizer.import_legacy_state` to import the old add-on
  `/data/load_optimizer.json` database into Home Assistant integration storage.
- Add `load_optimizer.mothball_legacy_addon` to publish guidance once the old
  add-on can be stopped and disabled.
- Document the add-on-to-integration migration path.
- Prefetch Home Assistant calendar events for green/blocked windows before each
  compatibility scan.

## 1.0.0

- Add the first HACS-compatible custom integration under
  `custom_components/load_optimizer`.
- Add `hacs.json` and integration metadata for the public Load Optimizer
  integration line.
- Add a UI config flow for an EV charging optimizer load.
- Reuse the existing Load Optimizer tariff parser inside the integration so
  `ai_feed`, structured `rates`, `prices`, `forecast`, and `all_rates` tariff
  entities remain supported.
- Add EV charging advisory entities for status, estimated cost, estimated
  profit, required battery energy, wall energy, next charging slot, charge-now,
  and ready-to-charge state.
- Add EV charging planning logic that chooses the cheapest required slots before
  an optional ready-by deadline and naturally prioritises negative-price slots.
- Keep physical charger control out of the integration v1.0 runtime; users can
  opt into Home Assistant automations using the published advisory entities.
- Retain the existing Home Assistant add-on in the repository as the legacy
  learned-appliance runtime while that engine is migrated into the integration.

## Unreleased

- Limit automatic normal dishwasher scheduling to one request per overnight
  window. Opening and closing the door after a completed overnight run no
  longer permits a second unattended normal run in the same night.

- Treat free and negative-price runs as explicit exceptions to normal program
  cooldowns. A qualifying high-power window may now select a recently used
  program without making it eligible for ordinary Now, Soon, Overnight, or
  Greenest recommendations. Keep the physical Bosch door, connection, remote
  start, per-window run limit, and dishwasher-idle gates in force.
- Make unattended dishwasher readiness appliance-specific. Active learning on
  a washing machine or robo-vac continues to block Load Optimizer restarts and
  updates, but no longer prevents an otherwise safe dishwasher request.
- Treat an explicitly selected program submitted with **Start Selected Program
  Now** as a direct household command. It bypasses the historical door-opened
  flag while retaining the physical closed-door, connection, remote-start,
  dishwasher-idle, and Bosch program-selectability checks. Engine-selected Now
  requests retain the historical door-opened safeguard.

- Add an optional side-by-side `Load Optimizer Lab` dashboard design with six
  views covering household controls, concrete overnight boundaries, every
  recommendation and cost statistic, learning models, Bosch/automation safety,
  execution audit data, system diagnostics, and the other configured
  appliances. Existing dashboards are unchanged while this design is refined.
- Preserve Markdown line breaks throughout the design-lab dashboard so tables
  render as tables rather than collapsed paragraphs. Make automation
  capabilities mobile-friendly, add helper fallbacks when optional app sensors
  are unavailable, and make the suggested dashboard registration admin-only.

- Keep each overnight recommendation inside one concrete local-time night. If
  the scheduler runs during the overnight window it now considers only the
  remainder of that night; during daytime it considers only the next window.
  This prevents a cheaper slot on the following evening from being queued at
  23:51 while the immediately current overnight window is skipped.

- Add a persistent manual special-price window with start, end, price, label,
  dashboard controls, and an app-published validation/status sensor. The app
  overlays this explicit window onto the tariff forecast without modifying the
  Bottlecap Dave source data.
- Treat both free and negative-price windows as opt-in automatic opportunities.
  A longer cycle remains eligible when its learned high-power phase fits inside
  the opportunity; the published recommendation still reports the real later
  finish and the paid cost outside the window.

- Treat an explicit Bosch terminal operation state (including `Ready`) as the
  authoritative end of an active dishwasher capture. Power debounce remains
  the fallback, preventing a finished cycle from blocking an eligible
  negative-price follow-up run.

- Publish each appliance's optimizer and cycle safety state before reading its
  source sensors, so a temporary source/API failure cannot leave a pending
  automatic plan blocked by `unknown` safety entities after restart.

- Add a Home Assistant-owned automatic-plan watchdog: committed dishwasher
  schedules remain executable during a Load Optimizer outage and report a
  precise stale-data warning.
- Add automatic-plan recovery when fresh optimizer data returns before the
  scheduled start, plus resilience status and execution-audit helpers.

## 0.8.85

- Refresh a pending automatic overnight request whenever its recommendation or
  travel deadline changes, allowing an earlier start or a shorter programme to
  replace a plan that no longer fits.
- Persist the queued predicted finish and re-check it immediately before an
  automatic start. If no fitting re-plan is available, continue only with an
  explicit deadline-overrun status, announcement, and audit reason rather than
  presenting the run as deadline-compliant.

- Publish every dishwasher request's program and scheduled start before changing
  its mode, preventing the executor from validating a new request against stale
  queue fields and cancelling a valid overnight recommendation.
- Add event-coded, contextual logs with bounded and credential-redacted support
  history in `sensor.load_optimizer_diagnostics`.
- Log app, scan, and cycle lifecycle events with actionable failure guidance.
- Isolate unexpected per-instance failures so healthy appliances continue to
  update, with full exception details available at debug level.

## 0.8.83

- Record terminal dishwasher execution outcomes in the Home Assistant Logbook
  with stable reason codes, readable details, and the revalidation snapshot.
- Record confirmed cycle-end events as completed, failed, aborted, or
  unconfirmed based on the appliance operation state.
- Distinguish cancelled, blocked, expired, and failed execution lifecycles.
- Explain exactly which queued-plan revalidation rule aborted a start, including
  the queued start, latest recommendation, confidence, and allowed time shift.
- Stop reporting that execution has started before the command sequence begins.

## 0.8.82

- Publish separately priced display options so dashboards can show manual-only
  programs without making them eligible for automatic selection.
- Label manual-only program rows in the dashboard recommendation tables.
- Use the app-published window-active sensor entities instead of nonexistent
  binary-sensor references.

## 0.8.81

- Clarify runtime health and active-capture status for live monitoring.
- Keep the optional Home Assistant automation package aligned with the app
  release.
- Reduce routine cost-forecast publication size to avoid oversized Home
  Assistant Recorder attributes.

## 0.8.80

- Align the optional Home Assistant automation package's registered version
  with the app release so a current deployment reports `current`.
- Add regression coverage for due-time automatic request revalidation and stale
  request handling.

## 0.8.79

- Preserve due automatic requests for execution instead of cancelling them
  during late recommendation revalidation.

## 0.8.78

- Explain blocked forecast gaps directly above the cost forecast chart.

## 0.8.77

- Use an ApexCharts-compatible area series for blocked-window shading.

## 0.8.76

- Shade configured blocked windows on the cost forecast chart.

## 0.8.75

- Put the Octopus price chart first and make it span the full dashboard width.
- Extend the chart to include tomorrow's rates when they are available.

## 0.8.74

- Add a compact persistent history of recent manual and automatic run outcomes.

## 0.8.73

- Record appliance state immediately after each automatic start command.

## 0.8.72

- Expose overnight and negative-price recommendation window-active sensors.

## 0.8.71

- Add a safe manual recommendation recalculation button and automation.

## 0.8.70

- Make execution lifecycle detection work correctly for every configured
  instance.

## 0.8.69

- Add an explicit execution lifecycle sensor distinguishing ready, starting,
  running, completed, and failed states.

## 0.8.68

- Surface start-request, appliance-confirmation, and queue-cancellation audit
  fields on the full dashboard.

## 0.8.67

- Add separate start-request, appliance-confirmation, failure, and queue-cancellation audit logging.

## 0.8.66

- Apply a configurable bounded cost weight to program preference rank so user
  preference influences normal selection without overriding large price gaps.

## 0.8.65

- Add a dashboard-visible data-freshness sensor based on the last completed
  app scan, marked stale after seven minutes.

## 0.8.64

- Notify Home Assistant when a dishwasher start is confirmed successfully.

## 0.8.63

- Notify Home Assistant when a requested dishwasher start fails, is blocked,
  or expires without starting.

## 0.8.62

- Add a periodic, non-destructive remote-activation preflight sensor.

## 0.8.61

- Keep readiness traffic lights green when the dishwasher is powered off but
  the engine is configured to power it on automatically; retain the power-off
  message as an informational warning.

## 0.8.60

- Preserve queued request mode, program override, recovery-watchdog opt-in,
  recovery timing, and configured add-on slug across Home Assistant restarts.
- Retain a safe built-in add-on slug fallback for new watchdog installations
  without overwriting a locally configured slug.

## 0.8.59

- Preserve the household's automatic overnight and automatic negative-price
  opt-in choices across Home Assistant restarts instead of forcing both helpers
  off at every startup.

## 0.8.58

- Detect configured Bosch door openings immediately instead of relying on a
  once-per-minute sample that could miss a short open-and-close event.
- Preserve the door-opened-since-last-cycle safety fact across Home Assistant
  restarts; it is still cleared whenever a new dishwasher cycle starts.

## 0.8.57

- Refresh automatic readiness traffic lights every minute and on direct engine
  state changes so helper-indirected Bosch prerequisites cannot leave stale
  startup blockers displayed.
- Render the dishwasher Program Catalogue from the dedicated catalogue entity
  instead of depending on a later three-entity dashboard join.

## 0.8.56

- Require the configured learned-confidence threshold before automatic
  overnight or negative-price requests can be created.
- Enforce `maximum_runs_per_window` for negative-price opportunities using
  recent learned-cycle history and the matched contiguous negative window.
- Revalidate queued automatic programs and confidence at execution time,
  cancelling plans that are no longer eligible.
- Add green, amber, and red overnight and negative-price readiness sensors with
  explicit blockers and warnings, plus dashboard traffic-light cards.

## 0.8.55

- Force a full Home Assistant entity republish every 15 minutes so dashboards
  and tables recover automatically after Home Assistant state loss or restart.
- Make the add-on `/health` endpoint fail when the main scan loop stops
  completing, allowing the Home Assistant Supervisor watchdog to restart a
  stalled process instead of only detecting a dead container.
- Keep the five-minute Home Assistant heartbeat and optional recovery package as
  a second independent stalled-app check.

## 0.8.54

- Confirm compatibility with BottlecapDave Octopus Energy v19.0.0 rate events.
- Replace discontinued Greener Nights and legacy Saving Sessions examples with
  provider-neutral green inputs and Octoplus Power Down entities.
- Accept future Power Down and Power Up session-list attribute names while
  retaining backwards compatibility with legacy Saving Sessions feeds.

## 0.8.53

- Publish a fresh status heartbeat every five minutes so Home Assistant can
  detect a stalled optimizer even when all other status attributes are unchanged.
- Add an optional, opt-in recovery watchdog package with a manual restart test,
  configurable stale threshold, and restart cooldown.
- Prevent a second unattended normal overnight request for at least 12 hours,
  while leaving negative-price reruns governed by their configured cooldown.
- Confirm compatibility with BottlecapDave Octopus Energy rate events through
  v18.3.3; no dependency on the deprecated target-rate sensors is required.

## 0.8.52
- Queue opt-in unattended normal dishwasher runs from the overnight
  recommendation only, and only after a fresh door opening since the previous
  cycle. Automatic normal mode no longer creates daytime immediate starts.
- Keep negative-price automation independent of the normal door and cooldown
  safeguards, while retaining its high-power-window fit check.
- Improve the dashboard's tariff axis baseline, show the program in the cost
  breakdown, and hide the zero-count remote-start-blocked list.

## 0.8.51
- Add an explicitly opt-in automatic normal-cycle mode for Dishwasher 1.
- Require restart safety, an idle dishwasher, a fresh door opening, a ready
  immediate recommendation, and a 30-minute request cooldown before an
  unattended normal start is requested.
- Keep negative-price automation separately opt-in and retain its high-power
  window safety check.
- Stop sending a misleading cancellation announcement whenever the dishwasher
  door is opened.

## 0.8.50
- Publish an estimated completion time for active captures when a learned runtime is available.
- Always publish a bounded cost breakdown for the recommended and start-now options.
- Add a tariff-horizon sensor so dashboards can match the available price horizon.

## 0.8.49

- Fail closed after a Home Assistant restart: normal automatic dishwasher starts
  remain blocked until the door has genuinely been opened since the prior cycle.

## 0.8.48

- Block normal automatic starts until the dishwasher door has been opened since
  the previous cycle.
- Require the learned high-power portion of a negative-price cycle to fit
  inside a negative-price window before allowing an automatic start.
- Publish the safety decision details for diagnostics and automation feedback.

## 0.8.47

- Publish the current tariff price as a dedicated per-instance sensor so
  dashboards can show the live import price without duplicating tariff parsing
  logic.

## 0.8.46

- Track Bosch start diagnostics in dedicated helper-backed sensors, including
  requested mode, Bosch program key, selected program, operation state, and
  readiness checks.
- Remember programs that fail remote-start validation and exclude them from
  automatic optimizer recommendations until a successful start clears them.
- Publish per-program automation capabilities so dashboards can show which
  learned programs are recommendable, negative-price eligible, or blocked from
  remote start.

## 0.8.45

- Publish a Dishwasher 1 automation package status sensor so Home Assistant can
  show whether the optional package YAML is missing, current, or stale after an
  app upgrade.
- Add an automation package version helper to the optional Dishwasher 1 Home
  Assistant package.
- Align the runtime app version reported by `sensor.load_optimizer_status` with
  the installable app manifest version.

## 0.8.44

- Stop the optional Home Assistant Bosch helper package from resetting
  user-configured Bosch entity helper values back to placeholder examples on
  reload or restart.
- Keep Bosch helper diagnostics from 0.8.43 so start failures show the exact
  configured entity IDs and states.

## 0.8.43

- Include the configured Bosch readiness entity IDs in dishwasher start failure
  messages so incorrect helper values are visible from Home Assistant entities
  and announcements.

## 0.8.42

- Allow manual `Start Selected Now` dishwasher requests to execute without
  requiring the corresponding optimizer recommendation entity to be ready.
- Mark captured dishwasher user requests as pending immediately so the
  execution status sensor no longer appears unconfigured while waiting to run.

## 0.8.41

- Allow the Dishwasher 1 `Start Selected Now` dashboard action to capture the
  selected override program immediately, even when that program is intentionally
  excluded from normal optimizer recommendations.
- Keep scheduled selected-program overrides tied to optimizer-provided candidate
  start times, while immediate selected-program overrides use the current time.

## 0.8.40

- Add Bosch dishwasher control helpers to the optional Home Assistant automation
  package so private appliance entity IDs can be configured locally without
  hardcoding them into public automation logic.
- Update dishwasher start automation variables to read the Bosch device, switch,
  select, button, and status entities from those helper values.

## 0.8.39

- Sanitize the public Bosch dishwasher automation package so it no longer
  includes user-specific entity IDs.
- Keep a last-good backup of the persisted learning database and quarantine
  unreadable state files instead of silently overwriting learned history.
- Interpret Home Assistant `input_datetime` schedule helpers in the configured
  tariff timezone when the helper value has no timezone offset.
- Log app option read failures clearly so configuration problems are easier to
  diagnose.

## 0.8.38

- Parse event-list blocked-window entities such as Octoplus Saving Session
  event feeds with `joined_events` and `available_events` attributes.
- Allow comma-separated green and blocked window entities so calendar and event
  sources can be combined.
- Publish clearer window-source diagnostics for event-list based green and
  blocked window sources.

## 0.8.37

- Publish per-program options on the `now`, `soon`, `overnight`, `greenest`,
  and `negative_price` recommendation entities.
- Add Dishwasher 1 override controls to the Home Assistant automation package
  so a selected program can use its own optimized start time.
- Keep the existing generic request buttons as engine-selected defaults.

## 0.8.36

- Add an opt-in Dishwasher 1 automatic negative-price request switch to the
  Home Assistant automation package.
- Route automatic negative-price opportunities through the same request helpers
  and Bosch execution safety checks as manual `now`, `soon`, and `overnight`
  requests.
- Add a short auto-request cooldown so a failed or missed automatic opportunity
  does not immediately loop every scheduler tick.

## 0.8.35

- Block schedule and intent automation readiness while an appliance instance is
  already running or being captured.
- Keep cost forecasts visible during an active cycle, but publish
  `cycle_running` and `reason: cycle_already_running` on automation-facing
  recommendation entities so unattended automation cannot start the same load
  twice.
- Document the current decision flow, including tariff, green-window,
  blocked-window, deadline, cooldown, negative-price, and active-cycle guards.

## 0.8.34

- Add optional provider-neutral `blocked_window_entity` support for no-run
  windows such as Octoplus Saving Sessions.
- Exclude any recommendation or cost-forecast candidate that overlaps a
  configured blocked window.
- Publish blocked-window source, window count, and rejected candidate count on
  cost entities for dashboard diagnostics.

## 0.8.33

- Publish configured green-window source, green-window count, and matching
  candidate count on the main cost entities so dashboards can distinguish
  missing configuration from a configured source with no overlapping candidates.

## 0.8.32

- Publish a compact `decision_policy` summary on cost, schedule, and intent
  recommendation entities so dashboards can explain selected programs,
  alternatives, cooldown rotation, and exclusions without enabling full
  diagnostics.
- Make the dishwasher automation package execute against the captured requested
  start helper instead of a moving live recommendation timestamp.
- Expire stale dishwasher start requests after a safety window, record the
  outcome, announce it, and clear request helpers to prevent repeated retries.

## 0.8.31

- Add optional `green_window_entity` support for supplier-agnostic greener-window
  scheduling comparisons.
- Publish greenest recommendation, greenest cost, and extra-cost-vs-cheapest
  entities when configured green windows overlap costed candidates.
- Document the provider-layer architecture so tariff, green-window, solar,
  battery, and calendar inputs remain optional context rather than core
  dependencies.

## 0.8.30

- Add execution-status publishing for optional Home Assistant start-attempt
  helpers.
- Extend the Dishwasher 1 automation package with durable start-attempt
  status, result, program, timestamp, and failure-reason helpers.
- Preserve Bosch start diagnostics separately from the scheduler request so
  failed starts can be reviewed after the request helpers are cleared.
- Re-check live Bosch/app state after each start step instead of relying on a
  stale automation-start snapshot.

## 0.8.29

- Add configurable per-program non-energy operating costs for fixed consumables,
  water, and wear-and-tear.
- Publish energy, non-energy, and total operating-cost breakdowns on cost and
  scheduling recommendation entities.
- Keep `estimated_overhead_cost_pence` as a backwards-compatible alias for the
  new `fixed_cost_pence` policy field.

## 0.8.28

- Reduce Home Assistant Recorder churn by skipping unchanged entity publishes.
- Save private app state only when learned or in-progress cycle data changes.
- Publish slimmer learned-program summaries without large profile/history arrays.
- Add `publish_diagnostics`, `publish_profile_data`, and
  `publish_cost_forecast` controls for storage-constrained installs.
- Document optional Recorder exclusions for Raspberry Pi and SD-card
  deployments.

## 0.8.27

- Publish compact per-instance profile data for dashboard power-profile charts.

## 0.8.26

- Detect Bosch dishwasher learned programs that are not available in the Home
  Assistant program selector before attempting a start.
- Report the unavailable program key and selectable Bosch options in the
  scheduler message helper.

## 0.8.25

- Write dishwasher execution breadcrumbs to the scheduler message helper after
  each Bosch start stage.
- Keep a visible success or failure summary in the scheduler helper after a
  manual start request completes.

## 0.8.24

- Make dishwasher failed-start diagnostics concise enough to appear in the
  announcement and scheduler helper.
- Try the standard Home Connect `start_program` service after the Home Connect
  Alt fallback if the Bosch button path still does not report a running cycle.

## 0.8.23

- Treat `QuickD` as its own Bosch dishwasher program key instead of mapping it
  to `Quick45`.

## 0.8.22

- Harden the dishwasher start automation by calling the Bosch power, program,
  and start entities directly.
- Preserve the dishwasher scheduler diagnostic message after a failed start
  attempt.
- Add Bosch selected-program and power-state details to failed-start
  diagnostics.

## 0.8.21

- Fix the runtime status entity reporting the old `0.8.18` app version after
  newer add-on releases were installed.
- Publish `sensor.load_optimizer_N_recommended_finish` for dashboard cards that
  need a first-class recommended finish timestamp entity.

## 0.8.20

- Harden the example Bosch dishwasher execution automation.
- Check Bosch connectivity, door, remote-control, and remote-start readiness
  before attempting a start.
- Power on the appliance, select the Bosch program entity, and press the Bosch
  start button before falling back to the direct Home Connect start service.
- Keep the scheduler diagnostic message visible after failed start attempts.

## 0.8.19

- Enforce `minimum_hours_between_runs` during scheduling and cost forecasting.
- Reject candidate start times that fall inside a program cooldown window so the
  optimiser can fall through to the next eligible cycle type.
- Publish cooldown diagnostics, including `cooldown_until`,
  `rejected_cooldowns`, and `reason: cooldown_active`.

## 0.8.18

- Add helper-driven travel/deadline scheduling constraints through
  `schedule_earliest_start_entity` and `schedule_latest_finish_entity`.
- Reject candidate starts that would finish after an active latest-finish
  deadline, while ignoring expired helper values.
- Add an optional Home Assistant TripIt-style deadline package example.
- Add `minimum_hours_between_runs` and `negative_price_priority` program-policy
  fields for the next negative-price automation phase.
- Treat `maximum_runs_per_window: 0` as unlimited for future negative-price
  planning.

## 0.8.17

- Add `sensor.load_optimizer_N_discovered_programs` to flag learned programs
  that do not yet have explicit policies.
- Add `sensor.load_optimizer_N_negative_price_recommendation` for automatic
  negative-price opportunity planning.
- Rank negative-price candidates by useful energy intensity so high-consumption,
  short-duration programs are preferred when users explicitly allow them.

## 0.8.16

- Add `sensor.load_optimizer_N_program_catalogue` to show learned and
  configured-but-unlearned programs together.
- Keep configured zero-run programs visible with policy, classification, and
  negative-price eligibility metadata.
- Support gradual real-world cycle discovery when appliance integrations do not
  expose a complete available-program list.

## 0.8.15

- Publish front-end friendly recommendation entities for `now`, `soon`, and
  `overnight` run intents.
- Include program, start, finish, cost, saving, confidence, and readiness
  attributes so Alexa, dashboards, and automations can stay simple.
- Keep the scheduling intelligence inside Load Optimizer instead of embedding
  tariff logic in voice or dashboard automations.

## 0.8.14

- Add `sensor.load_optimizer_restart_safety` to show whether restarting or
  updating the app is currently safe.
- Publish `restart_blocked` on the main status entity whenever any appliance
  cycle capture is active.
- Keep the existing interrupted-cycle protection so accidental restarts still
  discard incomplete learning data.

## 0.8.13

- Preserve usable representative power profiles when repairing suspicious
  learned cycles.
- Store compact power profiles with recent cycles so repaired learning models
  remain cost-forecastable.
- Rebuild a missing representative profile from the latest completed cycle when
  raw power samples are still available.

## 0.8.12

- Remove hardcoded `instance_1_*`, `instance_2_*`, and `instance_ids` add-on
  options from the public schema.
- Treat `instances_yaml` as the only appliance configuration source.
- Publish forecast diagnostics so missing forecast programs explain whether they
  were excluded by policy, profile quality, or tariff coverage.

## 0.8.11

- Publish forecast chart state using pence instead of forecast point count so
  ApexCharts labels generated cost values correctly.
- Keep forecast row count as the `forecast_points` attribute.
- Round estimated scheduled cost sensor states to 2 decimal places.
- Mark cheapest start sensors as timestamps for cleaner Home Assistant display.

## 0.8.10

- Add separate `cost_forecast_interval`, defaulting to 30 minutes, so charts use
  clean half-hour start times without reducing optimiser precision.

## 0.8.9

- Publish a per-instance cost forecast entity for charting estimated cycle cost
  by candidate start time and learned program.
- Add configurable `cost_forecast_hours`, defaulting to 12 hours.

## 0.8.8

- Round published pence-based cost and saving sensor states to 2 decimal
  places for cleaner dashboard cards.

## 0.8.7

- Publish separate best overnight and daytime cost comparison entities.
- Publish separate overnight and daytime savings versus starting now.
- Keep the selected recommendation logic unchanged while exposing clearer
  dashboard comparison data.

## 0.8.6

- Add schedule window preferences for `overnight_only`, `daytime_only`,
  `prefer_overnight`, and `prefer_daytime`.
- Default the overnight window to 20:00-08:00 in the configured tariff timezone.
- Publish selected window preference and whether the recommended start is
  overnight/daytime on cost and schedule entities.

## 0.8.5

- Add per-instance scheduling strategies:
  `cheapest_absolute`, `cheapest_earliest_finish`, and
  `cheapest_latest_finish`.
- Add a near-equivalent cost tolerance so earliest/latest finish strategies can
  choose between slots that cost effectively the same.
- Publish the selected strategy, cost tolerance, and recommended finish time on
  scheduling and cost entities.

## 0.8.4

- Add advisory scheduling entities for recommended start time, estimated
  scheduled cost, schedule status, and a read-only good-to-start signal.
- Add conservative schedule gating based on confidence and start-time tolerance.
- Keep scheduling read-only; this release does not trigger or start appliances.

## 0.8.3

- Add learning quality gates so suspiciously short, low-sample, or near-zero
  energy captures are discarded instead of being loaded into program models.
- Repair existing recent-cycle learning on startup by removing cycles that fail
  the same quality gates, reducing affected run counts, and clearing
  representative profiles that may already have absorbed bad data.
- Publish quality-excluded cycles through
  `sensor.load_optimizer_N_last_discarded_cycle`.

## 0.8.2

- Replace the unsupported repeatable add-on schema with a persisted
  `instances_yaml` option for scalable appliance configuration.
- Keep legacy `instance_ids` and `instance_N_*` fields active for existing
  installs while allowing unlimited instances through the YAML/JSON field.

## 0.8.1

- Exclude active cycles from learning when the app starts and detects that the
  capture was already in progress.
- Publish the excluded cycle as `sensor.load_optimizer_N_last_discarded_cycle`
  so interrupted runs remain visible without poisoning learned profiles.

## 0.8.0

- Add a repeatable `instances` add-on configuration list so the app can expand
  beyond two appliances without adding new static `instance_N_*` fields.
- Keep the older `instance_ids` and `instance_N_*` fields as backward-compatible
  configuration for existing installs while the migration path is proven.

## 0.7.10

- Remove retired local Home Assistant package, helper, template, dashboard, and
  Pyscript scaffolding from the public repository.
- Update architecture, naming, and setup documentation to describe the
  installable App as the supported runtime.
- Expose learned-program audit fields including first seen, last seen, profile
  count, and recent cycle summaries to make run-count issues diagnosable.

## 0.7.9

- Allow combined tariff sources to continue when one configured source is
  readable but currently has no rates, such as an empty next-day event before
  future Agile rates have been published.
- Publish per-source tariff parse errors without failing the whole cost
  estimator when at least one source has usable rates.

## 0.7.8

- Publish safe tariff diagnostics on cost status sensors when configured tariff
  entities are readable but do not expose a supported rate list.

## 0.7.7

- Add a Home Assistant template fallback for tariff entities whose rate lists
  are available through `state_attr()` but not returned in the normal state API
  payload.

## 0.7.6

- Add `tariff_entities` for combining multiple tariff sources, such as
  BottlecapDave Octopus Energy current-day and next-day rate events.
- Read nested tariff rate payloads from Home Assistant event entities.
- Keep `tariff_entity` as a backwards-compatible single-source option.
- Mark custom tariff feeds as compatibility sources rather than recommended
  public prerequisites.
- Document true operating cost as a deferred architectural consideration for
  water, consumables, equipment wear, and applicable battery degradation.
- Add a sanitized appliance and program-policy configuration example.

## 0.7.4

- Calculate completed-cycle energy from the captured power profile instead of
  relying primarily on daily energy counter deltas.
- Keep the energy sensor delta as diagnostic metadata when available, but avoid
  daily-counter reset problems for cycles that span midnight or follow another
  same-day cycle.
- Add regression coverage for daily energy counters resetting during a cycle.

## 0.7.3

- Expose reset request feedback on `sensor.load_optimizer_status`, including
  whether the configured reset request is pending, consumed, invalid, or partly
  invalid.
- Publish requested, processed, pending, and invalid reset IDs so users can see
  that a lingering one-shot reset value has already been handled.

## 0.7.2

- Make `reset_instance_ids` one-shot while the same value remains configured, so
  an accidental lingering reset value does not repeatedly clear new learning
  after every restart.
- Re-arm reset processing when `reset_instance_ids` is cleared.

## 0.7.1

- Add a manual `reset_instance_ids` safety valve for clearing selected
  appliance instance data without touching other instances.
- Warn through a Home Assistant persistent notification when the app starts
  while one or more instances are already mid-cycle.
- Expose active capture instances on `sensor.load_optimizer_status` to make
  restart/update interruptions visible.

## 0.7.0

- Add multi-instance appliance monitoring for the Home Assistant app.
- Keep existing installs on instance `1` by default while allowing
  comma-separated `instance_ids`, such as `1,2`.
- Publish each configured appliance under its own numbered sensor namespace,
  for example `sensor.load_optimizer_1_*` and `sensor.load_optimizer_2_*`.
- Add instance `2` add-on configuration fields for bringing a washing machine
  into the same learning and tariff-cost pipeline.

## 0.6.1

- Publish a per-tariff-window cost breakdown for profile-based estimates.
- Expose how much learned cycle energy falls into each half-hour price period.
- Preserve profile-weighted costing for cycles where high-power phases occur in
  cheaper or negative-price windows and low-power phases continue later.

## 0.6.0

- Add a read-only tariff cost-estimation engine.
- Accept optional OIE `ai_feed` and common structured Home Assistant rate data.
- Keep the tariff source configurable with no dependency on OIE or Octopus.
- Normalize prices to pence per kWh and timestamps to UTC.
- Scale representative power profiles to learned measured energy.
- Search policy-eligible five-minute start candidates and support negative prices.
- Reject incomplete tariff coverage instead of publishing a partial estimate.
- Publish cost status, cheapest start, expected cost, saving, confidence, and
  recommended program entities.

## 0.5.1

- Require only the program name and classification in each policy entry.
- Apply safe defaults when optional policy fields are omitted.
- Expose optional policy defaults on the program-policies sensor.
- Prevent incomplete but valid policy entries from disappearing on save.

## 0.5.0

- Add configurable per-program policy classifications.
- Keep user preferences separate from learned program measurements.
- Support preferred, alternative, maintenance, opportunistic, disabled, and
  unclassified programs.
- Add limits and explicit eligibility flags for normal and negative-price use.
- Publish resolved policies through `sensor.load_optimizer_1_program_policies`.

## 0.4.0

- Learn separate running statistics for each appliance program.
- Calculate expected runtime, energy, peak power, variation, and confidence.
- Build a compact representative 20-point power profile for each program.
- Publish learned models through `sensor.load_optimizer_1_learned_programs` and
  `sensor.load_optimizer_1_program_model`.
- Seed learning from the most recent compatible cycle after upgrade.

## 0.3.0

- Capture timestamped power and energy samples throughout each cycle.
- Persist the completed power profile with the learned cycle record.
- Publish the last profile through `sensor.load_optimizer_1_last_profile`.
- Preserve genuine low-power pauses while excluding the finish-confirmation tail.

## 0.2.1

- Exclude the finish-confirmation delay from learned runtime and finish time.
- Normalize Home Connect program identifiers into readable names.
- Retain the completed cycle's sample count.
- Cancel a pending finish when appliance power resumes.

## 0.2.0

- Add configurable monitoring for appliance instance 1.
- Publish the `sensor.load_optimizer_1_*` entity set automatically.
- Detect cycle starts and finishes from configurable power thresholds.
- Store run count, runtime, energy, peak power, program, and finish time.
- Remove private device identifiers from the public adapter examples.

## 0.1.0

- Add the initial Home Assistant App package.
- Add Supervisor-authenticated status publishing.
- Add persistent private data storage.
- Add an internal health endpoint for the Home Assistant watchdog.
