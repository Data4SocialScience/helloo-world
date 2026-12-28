from scripts.check_safety_mutex import SOURCE, violations


def test_IR03_guard():
    source = SOURCE.read_text()
    assert not violations(source)
    for action in ("open('x')", "logger.info('x')", "callback()", "await task", "db.fetch()"):
        assert violations(
            source.replace("with self._lock:", f"with self._lock:\n            {action}", 1)
        )
