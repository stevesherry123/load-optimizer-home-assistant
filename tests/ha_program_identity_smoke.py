"""Real HA: confirmed programme identity reaches the worker and survives reload."""
import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from homeassistant import loader
from homeassistant.bootstrap import async_from_config_dict
from homeassistant.core import HomeAssistant
from custom_components.load_optimizer.legacy_runtime import LegacyRuntime
from custom_components.load_optimizer.orchestration import NativeOrchestrator
from test_program_identity import ProgramIdentityTests


async def main():
    with TemporaryDirectory() as directory:
        hass = HomeAssistant(directory)
        hass.config.skip_pip = True
        loader.async_setup(hass)
        try:
            with patch('homeassistant.bootstrap.DEFAULT_INTEGRATIONS', set()):
                await async_from_config_dict({'homeassistant': {'time_zone': 'Europe/London'}}, hass)
            fixture = ProgramIdentityTests()
            fixture.setUp()
            instance = fixture.repair_fixture()
            controller = NativeOrchestrator(hass, SimpleNamespace(entry_id='synthetic'), None)
            controller.state.update(last_attempt=fixture.evidence['attempt'],
                last_start_decision_snapshot=fixture.evidence['snapshot'],
                run_history=fixture.evidence['history'],
                last_completed_capture_start=(datetime.fromisoformat(fixture.evidence['completed_capture_start']) + timedelta(seconds=7)).isoformat(),
                last_cycle_completed_at=(datetime.fromisoformat(fixture.evidence['completed_at']) + timedelta(seconds=6)).isoformat())
            runtime = LegacyRuntime(hass)
            runtime.schedule_config_provider = controller.configure_schedule
            await runtime.store.async_save({'schema_version': 1, 'instances': {'1': instance}})
            options = {'instances': [{'id': '1', 'name': 'Dishwasher', 'power_sensor': 'sensor.power',
                'program_sensor': 'sensor.program', 'state_sensor': 'sensor.operation'}]}
            hass.states.async_set('sensor.power', 0)
            hass.states.async_set('sensor.program', 'unknown')
            class Clock(datetime):
                current = fixture.start + timedelta(hours=5)
                @classmethod
                def now(cls, tz=None):
                    return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)
            with patch('custom_components.load_optimizer.legacy_runtime.datetime', Clock):
                result = await runtime.async_scan(options)
                repaired = runtime.state['instances']['1']
                assert repaired['runs'] == 3
                assert repaired['program_models']['Default']['runs'] == 2
                assert repaired['program_models']['Eco50']['runs'] == 1
                assert result.entities['sensor.load_optimizer_1_program_model']['state'] == 'Eco50'
                before = deepcopy(runtime.state)
                restored = LegacyRuntime(hass)
                restored.schedule_config_provider = controller.configure_schedule
                await restored.async_scan(options)
                assert restored.state == before
                # A new capture begins before native start confirmation is available.
                Clock.current += timedelta(days=1)
                attempt = Clock.current
                controller.state.update(last_attempt=attempt.isoformat(), run_history=[],
                    last_start_decision_snapshot={'action': 'execute', 'captured_at': attempt.isoformat(),
                                                  'request': {'program': 'Eco50', 'mode': 'automatic',
                                                      'recommendation_quote': {'program': 'Eco50',
                                                          'start': attempt.isoformat(),
                                                          'finish': (attempt + timedelta(minutes=8)).isoformat(),
                                                          'energy_kwh': 0.12, 'energy_cost_pence': 0,
                                                          'power_profile_basis': 'minute_energy_v1',
                                                          'minute_profile_sample_count': 5}}})
                for minute in range(1, 9):
                    Clock.current = attempt + timedelta(minutes=minute)
                    if minute == 3:
                        controller.state['run_history'] = [{'result': 'confirmed', 'reason': 'start_confirmed',
                            'program': 'Eco50', 'timestamp': Clock.current.isoformat()}]
                    hass.states.async_set('sensor.power', 1000 if minute < 8 else 0)
                    hass.states.async_set('sensor.operation', 'Run' if minute < 8 else 'Finished')
                    await restored.async_scan(options)
                learned = restored.state['instances']['1']
                assert learned['runs'] == 4
                assert learned['last_cycle']['program'] == 'Eco50'
                assert learned['last_cycle']['program_identity']['attempt'] == attempt.isoformat()
                assert learned['program_models']['Eco50']['runs'] == 2
                assert learned['program_models']['Default']['runs'] == 2
                assert learned['program_models']['Eco50']['recent_cycles'][-1]['minute_energy_profile']
                observation = learned['cycle_observations'][0]
                assert observation['forecast']['runtime_minutes'] == 8
                assert observation['mode'] == 'automatic'
                assert learned['first_minute_comparisons']['Eco50'] == observation
                assert learned['forecast_totals']['Eco50']['captures'] == 1
                reloaded = LegacyRuntime(hass)
                await reloaded.async_load()
                assert reloaded.state == restored.state
            print('Real HA: exact capture recovery, unchanged counts, idempotent reload and late-confirmed programme learning passed; no device commands')
        finally:
            await hass.async_stop(force=True)


if __name__ == '__main__':
    asyncio.run(main())
