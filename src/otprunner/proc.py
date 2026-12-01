"""Running external commands from asyncio code."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass


class ProcTimeout(asyncio.TimeoutError):
    pass


@dataclass
class Result:
    rc: int
    out: bytes
    err: bytes

    @property
    def text(self) -> str:
        return self.out.decode(errors="replace").strip()

    @property
    def error(self) -> str:
        return self.err.decode(errors="replace").strip()


async def run(cmd: list[str], timeout: float | None = None) -> Result:
    """Runs ``cmd`` and collects its output. Raises OSError if it cannot start, and ProcTimeout
    after ``timeout`` seconds. If the caller is cancelled or times out, the process is killed,
    so it is never left behind.
    """
    proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise ProcTimeout(f"{cmd[0]}: timed out") from None
    except asyncio.CancelledError:
        proc.kill()
        await proc.wait()
        raise
    return Result(proc.returncode, out, err)
