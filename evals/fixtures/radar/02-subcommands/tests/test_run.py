def test_run_exits_zero(radar):
    assert radar.cli("run") == 0


def test_run_fetches_through_the_injected_http(radar):
    radar.cli("run")
    assert radar.http.requests
