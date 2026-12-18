import datetime

import pytest

from ki_radar import main


class FakeHttp:
    """Answers every request with an empty feed and remembers the URLs."""

    def __init__(self):
        self.requests = []

    def get(self, url):
        self.requests.append(url)
        return ""


@pytest.fixture
def radar():
    """ki-radar with its outside world replaced: `cli(*argv)` runs main
    with a fake http client and a fixed clock."""

    class Radar:
        http = FakeHttp()
        now = datetime.datetime(2026, 12, 11, 9, 0)

        def cli(self, *argv):
            return main(list(argv), http=self.http, now=self.now)

    return Radar()
