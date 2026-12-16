"""CPU budgets and strip sizing, without starting a compiler or solver."""
import json
import struct
import unittest
from unittest.mock import patch

from scripts import local_compute as compute


class TopologyTests(unittest.TestCase):
    def test_local_snapshot_is_serializable_and_consistent(self):
        cpu = compute.cpu_info()
        self.assertLessEqual(1, cpu['usable'])
        self.assertLessEqual(cpu['usable'], cpu['available'])
        self.assertLessEqual(cpu['available'], cpu['logical'])
        if cpu['physical'] is not None:
            self.assertLessEqual(cpu['usable'], cpu['physical'])
            self.assertLessEqual(cpu['physical'], cpu['logical'])
        json.dumps(cpu, allow_nan=False)

    def test_count_windows_smt_siblings_once_in_the_allowed_group(self):
        def core(group, mask):
            # SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX + one GROUP_AFFINITY (Win64).
            return struct.pack('<II22xHQH6x', 0, 48, 1, mask, group)

        rows = core(0, 3) + core(0, 12) + core(1, 3) + core(1, 12)
        self.assertEqual(compute._windows_cores(rows, 1, 0b0011, 8), (4, 1))
        self.assertEqual(compute._windows_cores(rows, 0, 0b0101, 8), (4, 2))
        with self.assertRaises(ValueError):
            compute._windows_cores(rows[:-1], 0, 0b0101, 8)

    def test_missing_topology_is_conservative_and_keeps_affinity(self):
        with patch.object(compute, '_topology', return_value=(3, None, None)), \
                patch.object(compute.os, 'cpu_count', return_value=32):
            cpu = compute.cpu_info()
            self.assertIsNone(cpu['physical'])
            self.assertEqual((cpu['available'], cpu['usable']), (3, 1))
        with patch.object(compute, '_topology', side_effect=OSError), \
                patch.object(compute.os, 'cpu_count', return_value=None):
            cpu = compute.cpu_info()
            self.assertEqual((cpu['logical'], cpu['usable']), (1, 1))


class PlanTests(unittest.TestCase):
    cpu = dict(physical=16, logical=32, available=32, usable=16)

    def test_automatic_budget_keeps_foreground_capacity_and_limits_communication(self):
        for shape, expected in [((16, 8), 1), ((200, 100), 4), ((1024, 1024), 15)]:
            result = compute.plan(*shape, cpu=self.cpu)
            self.assertTrue(result['auto'])
            self.assertEqual(result['processes'], expected)
            self.assertEqual(result['recommended'], expected)
            self.assertTrue(result['reason'])
            json.dumps(result, allow_nan=False)

    def test_single_core_restricted_affinity_and_reprobe(self):
        one = dict(physical=1, logical=1, available=1, usable=1)
        limited = dict(self.cpu, available=6, usable=3)
        with patch.object(compute, 'cpu_info', side_effect=[one, limited, one]):
            self.assertEqual(compute.plan(400, 200)['processes'], 1)
            self.assertEqual(compute.plan(400, 200)['processes'], 2)
            with self.assertRaises(ValueError):
                compute.plan(400, 200, 2)

    def test_inconsistent_capacity_cannot_oversubscribe_threads(self):
        for bad in (dict(self.cpu, available=4), dict(self.cpu, usable=17),
                    dict(self.cpu, usable=True), dict(self.cpu, logical=1)):
            with self.subTest(cpu=bad), self.assertRaises(ValueError):
                compute.plan(200, 100, cpu=bad)

    def test_uneven_strips_are_allowed_with_hard_bounds(self):
        result = compute.plan(201, 100, 7, cpu=self.cpu)
        self.assertFalse(result['auto'])
        self.assertEqual((result['processes'], result['recommended']), (7, 4))
        self.assertEqual(compute.plan(19, 512, cpu=self.cpu)['max_processes'], 4)
        self.assertEqual(compute.plan(400, 200, 16, cpu=self.cpu)['processes'], 16)
        large = dict(physical=64, logical=128, available=128, usable=64)
        self.assertEqual(compute.plan(1024, 512, cpu=large)['max_processes'], 64)
        self.assertEqual(compute.plan(1024, 512, cpu=large)['recommended'], 63)
        for nx, ny, count in [(3, 2, 1), (8, 0, 1), (8, 8, 3), (200, 100, 17),
                              (200, 100, -1), (200, 100, True), (200, 100, '2'),
                              (200, 100, 1.0), (8.5, 2, 1), (8, True, 0)]:
            with self.subTest(nx=nx, ny=ny, processes=count), self.assertRaises(ValueError):
                compute.plan(nx, ny, count, cpu=self.cpu)
