"""Unit tests: business rules only, no server and no container."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from library import Library, Refused  # noqa: E402


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.library = Library({"b1": "One", "b2": "Two", "b3": "Three"}, max_reservations=2)

    def test_reserved_book_is_not_available(self):
        self.library.reserve("b1", "ada")
        self.assertFalse(self.library.books()[0]["available"])

    def test_book_cannot_be_reserved_twice(self):
        self.library.reserve("b1", "ada")
        with self.assertRaises(Refused):
            self.library.reserve("b1", "grace")

    def test_limit_applies_per_reader(self):
        self.library.reserve("b1", "ada")
        self.library.reserve("b2", "ada")
        with self.assertRaises(Refused):
            self.library.reserve("b3", "ada")
        self.library.reserve("b3", "grace")

    def test_only_the_reader_can_cancel(self):
        self.library.reserve("b1", "ada")
        with self.assertRaises(Refused):
            self.library.cancel("b1", "grace")
        self.library.cancel("b1", "ada")
        self.assertTrue(self.library.books()[0]["available"])


if __name__ == "__main__":
    unittest.main()
