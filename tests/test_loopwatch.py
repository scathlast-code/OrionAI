import asyncio
import logging
import time

import loopwatch


def _heavy():  # «важка» синхронна робота просто в циклі подій
    time.sleep(3.2)


def test_stall_reports_duration_and_culprit_on_first_line(caplog):
    async def main():
        loopwatch.start(limit=1.0)
        await asyncio.sleep(0.6)
        _heavy()
        await asyncio.sleep(1.5)
    with caplog.at_level(logging.WARNING, logger="orion.loopwatch"):
        asyncio.run(main())
    recs = [r.getMessage() for r in caplog.records if "завис" in r.getMessage()]
    assert recs, caplog.text
    first = recs[0].splitlines()[0]
    assert "тримало:" in first and "_heavy" in first and "test_loopwatch.py" in first, first
    dur = float(first.split("завис на ")[1].split(" с")[0])
    assert dur >= 2.5, first
