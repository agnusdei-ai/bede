def pytest_configure(config):
    config.addinivalue_line("markers", "unqualified: run with no qualified private AI configuration (Setup paused)")
