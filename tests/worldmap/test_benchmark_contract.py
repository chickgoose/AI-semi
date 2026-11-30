import unittest

from worldmap.benchmark import choose, fixed_ray


class BenchmarkContractTests(unittest.TestCase):
    def test_scale_and_bad_rays(self):
        self.assertEqual(fixed_ray((2., -1., 0.)), (4194304, -2097152, 0))
        for ray in [(0, 0, 0), (float('nan'), 1, 2), (float('inf'), 1, 2)]:
            with self.assertRaises(ValueError):
                fixed_ray(ray)

    def test_no_qualified_winner(self):
        self.assertEqual(choose([])['status'], 'NO_QUALIFIED_WINNER')

    def test_storage_not_runtime_or_accuracy_at_any_cost(self):
        def row(kind, cells, rms, passed):
            return {'grid': {'kind': kind}, 'cells': cells, 'rms_degrees': rms,
                    'max_degrees': rms, 'sampled_quality_pass': passed}
        rows = [row('cube', 10, .1, False), row('oct', 20, .4, True),
                row('erp', 30, .1, True)]
        self.assertEqual(choose(rows)['winner']['kind'], 'oct')


if __name__ == '__main__':
    unittest.main()
