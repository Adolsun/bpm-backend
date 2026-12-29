import unittest

from database import engine


class DatabaseEngineTests(unittest.TestCase):
    def test_checks_connection_health_before_checkout(self):
        self.assertTrue(engine.pool._pre_ping)

    def test_recycles_connections_before_mysql_idle_timeout(self):
        self.assertGreater(engine.pool._recycle, 0)
        self.assertLess(engine.pool._recycle, 28800)


if __name__ == "__main__":
    unittest.main()
