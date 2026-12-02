"""Boundary cases for pure measurement and aggregation functions."""

import unittest

from netbench.core.metrics import (
    CompletionStats,
    TrafficStats,
    goodput_mbps,
    merge_completion_stats,
    merge_traffic_stats,
    p95,
    p95_timeout_penalized,
    percentile,
    post_warmup_goodput_mbps,
)


class PercentileTests(unittest.TestCase):
    """Check sorting, interpolation, and quantile validation."""

    def test_empty(self):
        """Empty samples have no percentile."""
        self.assertIsNone(percentile([], 0.5))
        self.assertIsNone(p95([]))

    def test_single_sample(self):
        """Every quantile of a singleton equals that sample."""
        for probability in (0, 0.5, 0.95, 1):
            with self.subTest(probability=probability):
                self.assertEqual(percentile([7], probability), 7)

    def test_unsorted_input_is_not_mutated(self):
        """Sorting is local and accepts unordered input."""
        samples = [30, 0, 20, 10]
        self.assertEqual(percentile(samples, 0.5), 15)
        self.assertEqual(samples, [30, 0, 20, 10])

    def test_interpolation(self):
        """Fractional positions use (n - 1) times probability."""
        self.assertAlmostEqual(p95([0, 10]), 9.5)
        self.assertAlmostEqual(percentile([0, 10, 20, 30], 0.25), 7.5)

    def test_endpoints_duplicates_and_negative_values(self):
        """Generic quantiles support finite signed values and duplicates."""
        self.assertEqual(percentile([-3, 5, 5], 0), -3)
        self.assertEqual(percentile([-3, 5, 5], 1), 5)
        self.assertEqual(p95([5, 5, 5]), 5)

    def test_generator(self):
        """One-shot input iterables are consumed once."""
        self.assertEqual(percentile(iter([1, 3]), 0.5), 2)

    def test_invalid_probability_even_for_empty_input(self):
        """Invalid probabilities do not become missing-data results."""
        for probability in (-0.1, 1.1, float("nan"), float("inf"), True, "0.5"):
            with self.subTest(probability=probability):
                with self.assertRaises(ValueError):
                    percentile([], probability)

    def test_invalid_samples(self):
        """Reject nonfinite and nonnumeric samples."""
        for sample in (float("nan"), float("inf"), -float("inf"), True, "2", None):
            with self.subTest(sample=sample):
                with self.assertRaises(ValueError):
                    p95([sample])


class CompletionTests(unittest.TestCase):
    """Check failure penalties and exact completion-statistics pooling."""

    def test_no_attempts(self):
        """No successes and no failures produce no penalized p95."""
        self.assertIsNone(p95_timeout_penalized([], 0, 100))

    def test_success_only(self):
        """Without failures, penalized and ordinary p95 agree."""
        self.assertEqual(p95_timeout_penalized([20, 10], 0, 100), p95([20, 10]))
        self.assertAlmostEqual(p95_timeout_penalized([20, 10], 0, 100), 19.5)

    def test_success_above_timeout_is_not_clipped(self):
        """Sorted [100, 200]: .05 * 100 + .95 * 200 = 195, without clipping."""
        self.assertAlmostEqual(p95_timeout_penalized([200], 1, 100), 195)

    def test_failure_just_above_five_percent(self):
        """19 samples: position 18 * .95 = 17.1; .9 * 20 + .1 * 100 = 28."""
        self.assertAlmostEqual(p95_timeout_penalized(range(3, 21), 1, 100), 28)

    def test_failure_at_five_percent(self):
        """20 samples: position 19 * .95 = 18.05; .95 * 19 + .05 * 100 = 23.05."""
        self.assertAlmostEqual(p95_timeout_penalized(range(1, 20), 1, 100), 23.05)

    def test_failure_just_below_five_percent(self):
        """21 samples: position 20 * .95 = 19 selects success 20, below timeout."""
        self.assertAlmostEqual(p95_timeout_penalized(range(1, 21), 1, 100), 20)

    def test_mixed_success_and_failure(self):
        """A failure contributes a full timeout rather than elapsed time."""
        self.assertAlmostEqual(p95_timeout_penalized([10, 20], 1, 100), 92)

    def test_all_failures(self):
        """Every failure receives the same configured timeout."""
        self.assertEqual(p95_timeout_penalized([], 1, 100), 100)
        self.assertEqual(p95_timeout_penalized([], 8, 100), 100)
        self.assertIsNone(p95([]))

    def test_zero_completion(self):
        """Zero-length successful measurements are valid."""
        self.assertEqual(p95_timeout_penalized([0], 0, 100), 0)

    def test_invalid_failure_count(self):
        """Failure counts must be nonnegative integers."""
        for failures in (-1, 0.5, True, float("inf")):
            with self.subTest(failures=failures):
                with self.assertRaises(ValueError):
                    p95_timeout_penalized([1], failures, 100)

    def test_invalid_timeout(self):
        """Timeouts must be finite and strictly positive, even without attempts."""
        for timeout in (0, -1, float("nan"), float("inf"), True):
            with self.subTest(timeout=timeout):
                with self.assertRaises(ValueError):
                    p95_timeout_penalized([], 0, timeout)

    def test_invalid_completion(self):
        """Successful durations must be finite and nonnegative."""
        for sample in (-1, float("nan"), float("inf"), True):
            with self.subTest(sample=sample):
                with self.assertRaises(ValueError):
                    p95_timeout_penalized([sample], 0, 100)

    def test_samples_are_snapshotted(self):
        """Later caller mutations cannot change saved statistics."""
        samples = [10, 20]
        stats = CompletionStats(samples, 1, 100)
        samples.append(30)
        self.assertEqual(stats.success_samples_ms, (10, 20))

    def test_merge_empty(self):
        """No completion batches have no timeout or statistics."""
        self.assertIsNone(merge_completion_stats([]))

    def test_merge_single_batch(self):
        """Merging one batch preserves its measurements."""
        stats = CompletionStats((10,), 1, 100)
        self.assertEqual(merge_completion_stats([stats]), stats)

    def test_merge_pools_samples_and_failures(self):
        """Pooling preserves exact p95 rather than averaging batch percentiles."""
        first = CompletionStats((0, 10), 1, 100)
        second = CompletionStats((20,), 2, 100)
        merged = merge_completion_stats(iter([first, second]))
        self.assertEqual(merged, CompletionStats((0, 10, 20), 3, 100))
        self.assertEqual(p95(merged.success_samples_ms), 19)
        self.assertEqual(
            p95_timeout_penalized(
                merged.success_samples_ms,
                merged.failure_count,
                merged.request_timeout_ms,
            ),
            100,
        )
        self.assertEqual(first.success_samples_ms, (0, 10))

    def test_merge_penalized_p95_interpolates(self):
        """Sorted [10, 20, 100]: position 1.9 gives .1 * 20 + .9 * 100 = 92."""
        merged = merge_completion_stats([
            CompletionStats((10,), 1, 100),
            CompletionStats((20,), 0, 100),
        ])
        self.assertEqual(merged, CompletionStats((10, 20), 1, 100))
        self.assertAlmostEqual(
            p95_timeout_penalized(
                merged.success_samples_ms,
                merged.failure_count,
                merged.request_timeout_ms,
            ),
            92,
        )

    def test_merge_completion_in_multiple_stages(self):
        """Grouping batches preserves raw completions, failures, and both p95s."""
        batches = [
            CompletionStats((1.1, 2.2), 0, 100),
            CompletionStats((), 1, 100),
            CompletionStats((3.3,), 0, 100),
            CompletionStats((4.4,), 0, 100),
        ]
        direct = merge_completion_stats(batches)
        grouped = merge_completion_stats([
            merge_completion_stats(batches[:2]),
            merge_completion_stats(batches[2:]),
        ])
        self.assertEqual(grouped, direct)
        self.assertEqual(direct, CompletionStats((1.1, 2.2, 3.3, 4.4), 1, 100))
        self.assertAlmostEqual(
            p95(grouped.success_samples_ms), p95(direct.success_samples_ms)
        )
        self.assertAlmostEqual(
            p95_timeout_penalized(
                grouped.success_samples_ms,
                grouped.failure_count,
                grouped.request_timeout_ms,
            ),
            p95_timeout_penalized(
                direct.success_samples_ms,
                direct.failure_count,
                direct.request_timeout_ms,
            ),
        )

    def test_merge_empty_batches(self):
        """Empty batches retain their declared timeout when pooled."""
        self.assertEqual(
            merge_completion_stats([CompletionStats((), 0, 100)]),
            CompletionStats((), 0, 100),
        )

    def test_merge_rejects_different_timeouts(self):
        """Incompatible penalties cannot silently enter the same experiment."""
        with self.assertRaises(ValueError):
            merge_completion_stats([
                CompletionStats((), 0, 100), CompletionStats((), 1, 200)
            ])


class GoodputTests(unittest.TestCase):
    """Check byte accounting, measurement windows, and weighted pooling."""

    def test_decimal_megabits(self):
        """Goodput uses body bytes and decimal megabits per second."""
        self.assertEqual(goodput_mbps(1_000_000, 2), 4)

    def test_no_bytes_in_positive_window(self):
        """A positive silent window has zero goodput, not missing data."""
        self.assertEqual(goodput_mbps(0, 3), 0)

    def test_zero_duration(self):
        """An empty zero-time window is missing; bytes in zero time are invalid."""
        self.assertIsNone(goodput_mbps(0, 0))
        with self.assertRaises(ValueError):
            goodput_mbps(1, 0)

    def test_invalid_duration(self):
        """Reject negative, nonfinite, and nonnumeric durations."""
        for duration in (-1, float("nan"), float("inf"), True, "1"):
            with self.subTest(duration=duration):
                with self.assertRaises(ValueError):
                    goodput_mbps(0, duration)

    def test_invalid_bytes(self):
        """Body-byte counts must be nonnegative integers."""
        for body_bytes in (-1, 0.5, True, float("nan"), "1"):
            with self.subTest(body_bytes=body_bytes):
                with self.assertRaises(ValueError):
                    goodput_mbps(body_bytes, 1)

    def test_post_warmup(self):
        """Only supplied post-boundary bytes enter the shorter window."""
        self.assertEqual(post_warmup_goodput_mbps(2_000_000, 6, 2), 4)

    def test_zero_warmup(self):
        """Zero warmup uses the complete measurement duration."""
        self.assertEqual(post_warmup_goodput_mbps(1_000_000, 2, 0), 4)

    def test_no_post_warmup_window(self):
        """An empty post-warmup counter produces no rate without a window."""
        for duration, warmup in ((0, 0), (0, 2), (1, 2), (2, 2)):
            with self.subTest(duration=duration, warmup=warmup):
                self.assertIsNone(post_warmup_goodput_mbps(0, duration, warmup))

    def test_chunk_at_warmup_and_measurement_end(self):
        """Coincident chunk, end, and warmup times leave the second counter empty."""
        measurement_seconds = 2
        warmup_s = 2
        chunks = [(2, 100)]
        body_bytes = sum(chunk_bytes for _, chunk_bytes in chunks)
        post_warmup_body_bytes = sum(
            chunk_bytes for received_s, chunk_bytes in chunks
            if measurement_seconds > warmup_s
            and warmup_s <= received_s <= measurement_seconds
        )
        self.assertEqual(body_bytes, 100)
        self.assertEqual(post_warmup_body_bytes, 0)
        self.assertIsNone(post_warmup_goodput_mbps(
            post_warmup_body_bytes, measurement_seconds, warmup_s
        ))

    def test_measurement_ends_before_warmup(self):
        """Chunks received before warmup count only toward overall goodput."""
        measurement_seconds = 1
        warmup_s = 2
        chunks = [(0.5, 40), (1, 60)]
        body_bytes = sum(chunk_bytes for _, chunk_bytes in chunks)
        post_warmup_body_bytes = sum(
            chunk_bytes for received_s, chunk_bytes in chunks
            if measurement_seconds > warmup_s
            and warmup_s <= received_s <= measurement_seconds
        )
        self.assertEqual(body_bytes, 100)
        self.assertEqual(post_warmup_body_bytes, 0)
        self.assertIsNone(post_warmup_goodput_mbps(
            post_warmup_body_bytes, measurement_seconds, warmup_s
        ))

    def test_positive_bytes_without_post_warmup_window(self):
        """Positive post-warmup bytes in zero time remain inconsistent."""
        for duration, warmup in ((0, 0), (0, 2), (1, 2), (2, 2)):
            with self.subTest(duration=duration, warmup=warmup):
                with self.assertRaises(ValueError):
                    post_warmup_goodput_mbps(100, duration, warmup)

    def test_silent_post_warmup_window(self):
        """An existing post-warmup window with no bytes has rate zero."""
        self.assertEqual(post_warmup_goodput_mbps(0, 10, 5), 0)

    def test_invalid_warmup_inputs(self):
        """Warmup calculations validate both durations before subtraction."""
        for invalid in (-1, float("nan"), float("inf"), True):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    post_warmup_goodput_mbps(0, 10, invalid)
                with self.assertRaises(ValueError):
                    post_warmup_goodput_mbps(0, invalid, 5)
        with self.assertRaises(ValueError):
            post_warmup_goodput_mbps(-1, 10, 5)

    def test_merge_unequal_windows_including_silence(self):
        """Pooling weights rates by time and includes windows without bytes."""
        batches = [TrafficStats(1_000_000, 1), TrafficStats(0, 3)]
        merged = merge_traffic_stats(iter(batches))
        self.assertEqual(merged, TrafficStats(1_000_000, 4))
        self.assertEqual(goodput_mbps(merged.body_bytes, merged.duration_s), 2)

    def test_merge_empty_and_zero_windows(self):
        """An empty pool and zero-time windows have neutral byte/time totals."""
        self.assertEqual(merge_traffic_stats([]), TrafficStats(0, 0))
        self.assertEqual(
            merge_traffic_stats([TrafficStats(0, 0), TrafficStats(0, 2)]),
            TrafficStats(0, 2),
        )

    def test_merge_single_batch(self):
        """A single traffic window retains its byte count and duration."""
        stats = TrafficStats(50, 0.25)
        self.assertEqual(merge_traffic_stats([stats]), stats)


    def test_merge_traffic_in_multiple_stages(self):
        """Grouping fractional windows preserves bytes, exposure time, and goodput."""
        batches = [
            TrafficStats(100_000, 0.1),
            TrafficStats(200_000, 0.2),
            TrafficStats(0, 0.3),
            TrafficStats(300_000, 0.4),
        ]
        direct = merge_traffic_stats(batches)
        grouped = merge_traffic_stats([
            merge_traffic_stats(batches[:2]),
            merge_traffic_stats(batches[2:]),
        ])
        self.assertEqual(direct.body_bytes, 600_000)
        self.assertEqual(grouped.body_bytes, direct.body_bytes)
        self.assertAlmostEqual(direct.duration_s, 1.0)
        self.assertAlmostEqual(grouped.duration_s, direct.duration_s)
        self.assertAlmostEqual(
            goodput_mbps(grouped.body_bytes, grouped.duration_s),
            goodput_mbps(direct.body_bytes, direct.duration_s),
        )

    def test_merge_post_warmup_windows_then_goodput(self):
        """Pool 3 MB over 1.5 + 2.5 + 2 seconds, including silence, for 4 Mbps."""
        windows = [
            (1_000_000, 2.0, 0.5),
            (2_000_000, 3.5, 1.0),
            (0, 2.5, 0.5),
            (0, 0.5, 1.0),
        ]
        batches = []
        for body_bytes, measurement_seconds, warmup_s in windows:
            stats = TrafficStats(body_bytes, max(0.0, measurement_seconds - warmup_s))
            self.assertEqual(
                goodput_mbps(stats.body_bytes, stats.duration_s),
                post_warmup_goodput_mbps(body_bytes, measurement_seconds, warmup_s),
            )
            batches.append(stats)
        merged = merge_traffic_stats(batches)
        self.assertEqual(merged.body_bytes, 3_000_000)
        self.assertAlmostEqual(merged.duration_s, 6.0)
        self.assertAlmostEqual(goodput_mbps(merged.body_bytes, merged.duration_s), 4.0)

if __name__ == "__main__":
    unittest.main()
