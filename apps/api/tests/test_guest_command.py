"""The read-only guest-agent command the Blue scoring reader uses to read logs."""

from __future__ import annotations

import base64
from unittest.mock import MagicMock

from app.runners.adapter import GuestExecResult
from app.runners.mock_adapter import MockProxmoxAdapter
from app.runners.real_adapter import RealProxmoxAdapter


async def test_mock_records_the_call_and_uses_the_responder():
    a = MockProxmoxAdapter(templates={"tpl": 9000})

    # No responder: an empty, successful result, and the call is recorded.
    first = await a.run_guest_command(9000, "pve", "cat /var/log/rsyncd.log")
    assert first == GuestExecResult(exit_code=0, stdout="", stderr="")
    assert a.guest_commands == [(9000, "cat /var/log/rsyncd.log", False)]

    # A responder lets a test stand in log output for a given machine.
    def responder(vmid: int, script: str, windows: bool) -> GuestExecResult:
        return GuestExecResult(exit_code=0, stdout=f"{vmid}:{windows}", stderr="")

    a.guest_responder = responder
    out = await a.run_guest_command(9000, "pve", "Get-WinEvent", windows=True)
    assert out.stdout == "9000:True"
    assert a.guest_commands[-1] == (9000, "Get-WinEvent", True)


def _adapter_with_client() -> tuple[RealProxmoxAdapter, MagicMock, MagicMock]:
    a = RealProxmoxAdapter(host="pve", port=8006, user="u", token_id="u!t", token_secret="x")
    client = MagicMock()
    exec_obj = MagicMock()
    exec_obj.post.return_value = {"pid": 7}
    status_obj = MagicMock()
    status_obj.get.return_value = {
        "exited": 1,
        "exitcode": 0,
        "out-data": "RESULT",
        "err-data": "",
    }
    agent = client.nodes.return_value.qemu.return_value.agent
    agent.side_effect = lambda which: exec_obj if which == "exec" else status_obj
    a._client = client
    return a, exec_obj, status_obj


async def test_real_runs_linux_with_bash_and_returns_output():
    a, exec_obj, _ = _adapter_with_client()
    result = await a.run_guest_command(130, "pve", "cat /var/log/rsyncd.log")
    assert result == GuestExecResult(exit_code=0, stdout="RESULT", stderr="")
    assert exec_obj.post.call_args.kwargs["command"] == [
        "/bin/bash",
        "-lc",
        "cat /var/log/rsyncd.log",
    ]


async def test_real_runs_windows_as_encoded_powershell():
    a, exec_obj, _ = _adapter_with_client()
    script = "Get-WinEvent -LogName Security -MaxEvents 1"
    await a.run_guest_command(100, "pve", script, windows=True)
    command = exec_obj.post.call_args.kwargs["command"]
    assert command[0] == "powershell.exe" and command[-2] == "-EncodedCommand"
    decoded = base64.b64decode(command[-1]).decode("utf-16le")
    assert decoded == script
