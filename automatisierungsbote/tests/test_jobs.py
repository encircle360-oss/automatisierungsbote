"""What bounds the evaluation job: the queue and the timeout it is enqueued with, from the longest call of a model
step, and how often a job that never came back is tried."""

from unittest import TestCase

from automatisierungsbote.core.jobs import (
	ATTEMPT_LIMIT,
	LONG_QUEUE,
	MARGIN,
	MODELS,
	SHORT_QUEUE,
	SHORT_TIMEOUT,
	exhausted,
	job_limits,
	model_seconds,
	question_seconds,
)


class JobLimitsTest(TestCase):
	def test_an_evaluation_without_a_long_call_keeps_the_short_queue_and_its_timeout(self):
		self.assertEqual(job_limits(0), (SHORT_QUEUE, SHORT_TIMEOUT))
		self.assertEqual(job_limits(30), (SHORT_QUEUE, SHORT_TIMEOUT))
		self.assertEqual(job_limits(SHORT_TIMEOUT - MARGIN), (SHORT_QUEUE, SHORT_TIMEOUT))

	def test_a_longer_call_moves_the_job_to_the_long_queue_with_a_timeout_that_holds_it_and_a_margin(self):
		self.assertEqual(job_limits(SHORT_TIMEOUT - MARGIN + 1), (LONG_QUEUE, SHORT_TIMEOUT + 1))
		self.assertEqual(job_limits(900), (LONG_QUEUE, 900 + MARGIN))

	def test_the_timeout_always_exceeds_the_longest_call(self):
		for call in range(0, 1500, 7):
			with self.subTest(call=call):
				self.assertGreaterEqual(job_limits(call)[1], call + MARGIN)

	def test_a_job_that_never_came_back_is_tried_a_limited_number_of_times(self):
		self.assertEqual(ATTEMPT_LIMIT, 3)
		self.assertEqual([exhausted(count) for count in range(5)], [False, False, False, True, True])

	def test_the_calls_of_one_evaluation_follow_one_another_and_all_count(self):
		self.assertEqual(MODELS, 2)
		self.assertEqual(model_seconds(30, 1, 1), 30)
		self.assertEqual(model_seconds(900, 2, 2), 3600)
		self.assertEqual(model_seconds(100, 3), 100 * 3 * MODELS)
		self.assertEqual(job_limits(model_seconds(900, 2, 2)), (LONG_QUEUE, 3600 + MARGIN))
		self.assertEqual(job_limits(model_seconds(30, 2, 2)), (SHORT_QUEUE, SHORT_TIMEOUT))
		self.assertEqual(job_limits(model_seconds(100, 2, 2)), (LONG_QUEUE, 400 + MARGIN))

	def test_a_question_that_is_followed_by_another_takes_the_time_of_both(self):
		self.assertEqual(question_seconds(600, 2), model_seconds(600, 2))
		self.assertEqual(question_seconds(600, 2, (900, 1)), model_seconds(600, 2) + model_seconds(900, 1))
		self.assertEqual(question_seconds(600, 2, (900, 1), 1), 1200 + 900)
