import asyncio
import os

import pytest

from otprunner import proc


async def test_output_and_return_code():
    r = await proc.run(["sh", "-c", "echo hi; echo oops >&2; exit 3"])
    assert (r.rc, r.text, r.error) == (3, "hi", "oops")


async def test_timeout_kills_the_process(tmp_path):
    pid = tmp_path / "pid"
    with pytest.raises(proc.ProcTimeout):
        await proc.run(["sh", "-c", f"echo $$ > {pid}; exec sleep 30"], timeout=0.3)
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)


async def test_cancel_kills_the_process(tmp_path):
    pid = tmp_path / "pid"
    task = asyncio.create_task(proc.run(["sh", "-c", f"echo $$ > {pid}; exec sleep 30"]))
    while not pid.exists() or not pid.read_text():
        await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid.read_text()), 0)
