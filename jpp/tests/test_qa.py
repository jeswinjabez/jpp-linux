"""Every job has its QA case. A new feature can't come without one."""
import os
import sys
import unittest

import helpers  # noqa: F401
from jpp import spec

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "qa"))
import jobs  # noqa: E402

HOW = "Write a check that does the job for real (areas_*.py or qa/gaps/*.py), then run: python3 qa/jobs.py"


class EveryJob(unittest.TestCase):
    def test_every_job_has_its_qa_case(self):
        listed = jobs.listed()
        self.assertEqual(sorted(set(spec.JOBS) - set(listed)), [], HOW)
        self.assertEqual(sorted(set(listed) - set(spec.JOBS)), [], "These jobs are gone. Run: python3 qa/jobs.py")

    def test_no_new_job_is_only_opened(self):
        self.assertEqual(sorted(j for j, real in jobs.listed().items() if not real and j not in jobs.NOT_YET), [], HOW)
        self.assertEqual(sorted(set(jobs.NOT_YET) - set(spec.JOBS)), [])


if __name__ == "__main__":
    unittest.main()
