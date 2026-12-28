"""Run the unit tests and write a JUnit XML report, the format most CI platforms can read.

Usage: run_unit.py REPORT.xml   (exit code 1 if a test failed or if no test ran)
"""
import sys
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


class Result(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.cases = []

    def startTest(self, test):
        self._started = time.time()
        self.cases.append([test, 0.0, None])
        super().startTest(test)

    def stopTest(self, test):
        self.cases[-1][1] = time.time() - self._started
        super().stopTest(test)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.cases[-1][2] = self._exc_info_to_string(err, test)

    def addError(self, test, err):
        super().addError(test, err)
        problem = self._exc_info_to_string(err, test)
        if self.cases and self.cases[-1][0] is test:
            self.cases[-1][2] = problem
        else:  # error outside a test, for example in setUpClass
            self.cases.append([test, 0.0, problem])


suite = unittest.defaultTestLoader.discover(str(Path(__file__).parent), pattern="test_*.py")
result = unittest.TextTestRunner(resultclass=Result, verbosity=2).run(suite)
failed = sum(1 for case in result.cases if case[2])
root = ET.Element("testsuite", name="unit", tests=str(len(result.cases)), failures=str(failed))
for test, seconds, problem in result.cases:
    case = ET.SubElement(root, "testcase", name=test.id(), time=f"{seconds:.4f}")
    if problem:
        ET.SubElement(case, "failure").text = problem
ET.ElementTree(root).write(sys.argv[1], encoding="utf-8", xml_declaration=True)
sys.exit(0 if result.testsRun and result.wasSuccessful() else 1)
