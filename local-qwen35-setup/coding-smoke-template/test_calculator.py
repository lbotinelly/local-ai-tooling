import unittest

from calculator import divide


class DivideTests(unittest.TestCase):
    def test_regular_division(self) -> None:
        self.assertEqual(divide(9, 3), 3)

    def test_zero_count_has_clear_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "count must not be zero"):
            divide(9, 0)


if __name__ == "__main__":
    unittest.main()
