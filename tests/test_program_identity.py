"""Programme identity must belong to the captured wash, never a stale selection."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'custom_components/load_optimizer'))
from legacy import app_runtime as app
from test_minute_profiles import cycle


class ProgramIdentityTests(unittest.TestCase):
    def setUp(self):
        self.start = datetime(2026, 11, 30, 2, 30, tzinfo=timezone.utc)
        self.config = {'instance_id': '1', 'name': 'Dishwasher', 'power_sensor': 'sensor.power',
                       'energy_sensor': 'sensor.energy', 'program_sensor': 'sensor.program',
                       'state_sensor': '', 'active_power_threshold': 10, 'finish_delay': 2}
        self.evidence = {'attempt': self.start.isoformat(),
                         'snapshot': {'action': 'execute', 'captured_at': self.start.isoformat(),
                                      'request': {'program': 'Eco50'}},
                         'history': [{'result': 'confirmed', 'reason': 'start_confirmed', 'program': 'Eco50',
                                      'timestamp': (self.start + timedelta(minutes=3)).isoformat()}]}
        self.config['program_execution_evidence'] = self.evidence

    def test_confirmation_can_arrive_after_capture_begins(self):
        capture_start = self.start + timedelta(minutes=1)
        self.assertIsNone(app.confirmed_capture_program(self.config, capture_start, self.start))
        identity = app.confirmed_capture_program(self.config, capture_start, self.start + timedelta(minutes=4))
        self.assertEqual(identity['program'], 'Eco50')
        self.assertEqual(identity['source'], 'confirmed_native_start')

    def test_wrong_stale_failed_future_and_consumed_starts_are_rejected(self):
        for mutation in ('other_instance', 'stale', 'before_attempt', 'failed', 'wrong_program',
                         'snapshot_mismatch', 'no_snapshot', 'future', 'consumed'):
            with self.subTest(mutation=mutation):
                config = deepcopy(self.config)
                evidence = config['program_execution_evidence']
                capture_start = self.start + timedelta(minutes=1)
                now = self.start + timedelta(minutes=4)
                if mutation == 'other_instance': config['instance_id'] = '2'
                if mutation == 'stale': capture_start += timedelta(days=1)
                if mutation == 'before_attempt': capture_start -= timedelta(minutes=2)
                if mutation == 'failed': evidence['history'][0]['result'] = 'failed'
                if mutation == 'wrong_program': evidence['history'][0]['program'] = 'Quick45'
                if mutation == 'snapshot_mismatch': evidence['snapshot']['captured_at'] = '2026-11-29T02:30:00Z'
                if mutation == 'no_snapshot': evidence['snapshot'] = None
                if mutation == 'future': now = self.start
                if mutation == 'consumed': evidence['completed_capture_start'] = capture_start.isoformat()
                self.assertIsNone(app.confirmed_capture_program(config, capture_start, now))

    def simulate_capture(self, *, confirm=True, program='unknown', conflict=False):
        database = {'instances': {}}
        sources = {'sensor.power': {'state': '1000'}, 'sensor.energy': {'state': '1'},
                   'sensor.program': {'state': program}}
        with patch.object(app, 'source_state', side_effect=lambda token, entity: sources.get(entity)), \
                patch.object(app, 'api_request'), patch.object(app, 'publish_entity'):
            for minute in range(1, 10):
                self.evidence['history'][0]['result'] = 'confirmed' if confirm and minute >= 3 else 'failed'
                if conflict and minute == 5: sources['sensor.program']['state'] = 'Quick45'
                if minute >= 8: sources['sensor.power']['state'] = '0'
                app.update_instance('synthetic', database, self.config, self.start + timedelta(minutes=minute))
        return database['instances']['1']

    def test_unknown_sensor_learns_confirmed_programme_and_minute_profile(self):
        instance = self.simulate_capture()
        self.assertEqual(instance['runs'], 1)
        self.assertNotIn('Default', instance['program_models'])
        self.assertEqual(instance['last_cycle']['program'], 'Eco50')
        self.assertEqual(instance['last_cycle']['program_identity']['source'], 'confirmed_native_start')
        self.assertIsNotNone(instance['program_models']['Eco50']['recent_cycles'][0]['minute_energy_profile'])
        self.assertNotIn('capture_program_identity', instance)

    def test_unknown_without_confirmed_start_is_retained_but_not_learned(self):
        instance = self.simulate_capture(confirm=False)
        self.assertEqual(instance.get('runs', 0), 0)
        self.assertFalse(instance.get('program_models'))
        self.assertEqual(instance['last_discarded_cycle']['exclusion_reason'], 'program_identity_unavailable')
        self.assertGreater(len(instance['last_discarded_cycle']['power_profile']), 0)

    def test_sensor_identity_still_supports_manual_washes(self):
        instance = self.simulate_capture(confirm=False, program='Quick45')
        self.assertEqual(instance['last_cycle']['program'], 'Quick45')
        self.assertEqual(instance['runs'], 1)

    def test_conflicting_identity_is_excluded(self):
        instance = self.simulate_capture(conflict=True)
        self.assertEqual(instance.get('runs', 0), 0)
        self.assertEqual(instance['last_discarded_cycle']['exclusion_reason'], 'program_identity_changed_during_cycle')

    def test_no_programme_sensor_retains_generic_default_learning(self):
        self.config['program_sensor'] = ''
        self.config.pop('program_execution_evidence')
        instance = self.simulate_capture(confirm=False)
        self.assertEqual(instance['last_cycle']['program'], 'Default')
        self.assertEqual(instance['program_models']['Default']['runs'], 1)

    def repair_fixture(self):
        instance = {'runs': 3}
        for index in range(2):
            row = cycle(index)
            row['program'] = 'unknown'
            app.update_program_model(instance, row)
        last = cycle(2)
        last['program'] = 'unknown'
        last['start'] = (self.start + timedelta(minutes=1)).isoformat()
        last['finish'] = (self.start + timedelta(minutes=267)).isoformat()
        app.update_program_model(instance, last)
        instance['last_cycle'] = last
        self.evidence['completed_capture_start'] = last['start']
        self.evidence['completed_at'] = last['finish']
        return instance

    def test_exact_retained_capture_repair_preserves_totals_and_is_idempotent(self):
        instance = self.repair_fixture()
        original = deepcopy(instance)
        self.assertTrue(app.repair_unidentified_last_capture(instance, self.config, self.start + timedelta(hours=5)))
        self.assertEqual(instance['runs'], 3)
        self.assertEqual(instance['program_models']['Default']['runs'], 2)
        self.assertEqual(instance['program_models']['Eco50']['runs'], 1)
        self.assertEqual(instance['program_identity_repair']['original_default_model'], original['program_models']['Default'])
        self.assertEqual(instance['last_cycle']['power_profile'], original['last_cycle']['power_profile'])
        self.assertIsNotNone(instance['program_models']['Eco50']['recent_cycles'][0]['minute_energy_profile'])
        before = deepcopy(instance)
        self.assertFalse(app.repair_unidentified_last_capture(instance, self.config, self.start + timedelta(hours=5)))
        self.assertEqual(before, instance)

    def test_recovery_accepts_bounded_ha_publication_delay_at_both_ends(self):
        instance = self.repair_fixture()
        last = instance['last_cycle']
        self.evidence['completed_capture_start'] = (datetime.fromisoformat(last['start']) + timedelta(seconds=7)).isoformat()
        self.evidence['completed_at'] = (datetime.fromisoformat(last['finish']) + timedelta(seconds=6)).isoformat()
        self.assertTrue(app.repair_unidentified_last_capture(instance, self.config, self.start + timedelta(hours=5)))
        self.assertEqual(instance['runs'], 3)
        self.assertEqual(instance['last_cycle']['program'], 'Eco50')

    def test_recovery_requires_both_ends_within_publication_delay_bound(self):
        for key in ('completed_capture_start', 'completed_at'):
            for delay in (-1, 31, None):
                with self.subTest(key=key, delay=delay):
                    instance = self.repair_fixture()
                    if delay is None:
                        self.evidence.pop(key)
                    else:
                        self.evidence[key] = (datetime.fromisoformat(self.evidence[key]) + timedelta(seconds=delay)).isoformat()
                    before = deepcopy(instance)
                    self.assertFalse(app.repair_unidentified_last_capture(instance, self.config, self.start + timedelta(hours=5)))
                    self.assertEqual(instance, before)

    def test_reload_quality_checks_preserve_known_historical_models(self):
        instance = self.repair_fixture()
        database = {"instances": {"1": instance}}
        before = deepcopy(database)
        app.repair_learning_quality(database, [self.config])
        self.assertEqual(database, before)

    def test_unsafe_historical_repair_is_a_noop(self):
        for mutation in ('truncated', 'different_capture', 'duplicate', 'incomplete_power', 'different_record', 'active'):
            with self.subTest(mutation=mutation):
                instance = self.repair_fixture()
                if mutation == 'truncated': instance['program_models']['Default']['runs'] = 11
                if mutation == 'different_capture': self.evidence['completed_capture_start'] = '2026-11-29T02:31:00Z'
                if mutation == 'duplicate': instance['program_models']['Eco50'] = deepcopy(instance['program_models']['Default'])
                if mutation == 'incomplete_power': instance['last_cycle']['power_profile'] = []
                if mutation == 'different_record': instance['last_cycle']['energy_kwh'] += .1
                if mutation == 'active': instance['cycle_start'] = self.start.isoformat()
                before = deepcopy(instance)
                self.assertFalse(app.repair_unidentified_last_capture(instance, self.config, self.start + timedelta(hours=5)))
                self.assertEqual(instance, before)


if __name__ == '__main__':
    unittest.main()
