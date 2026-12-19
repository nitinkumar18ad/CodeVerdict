import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from codeverdict.static import analyze
from codeverdict_mcp.session import Denied, Session, check_path
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp_fixture import FILES, load, scan

URL = "https://github.com/demo/example"
TOOLS = {
    "get_repository_metadata",
    "get_repository_structure",
    "get_file_dependencies",
    "read_file",
    "get_function_definition",
    "search_code",
    "semantic_code_search",
    "run_static_analysis",
    "get_code_quality_report",
    "get_review_findings",
    "suggest_code_improvements",
}


@pytest.mark.parametrize("path", ["/abs", "../secret", "a/../b", r"C:\Users\a", "x%2f..", "a//b"])
def test_path(path):
    with pytest.raises(Denied):
        check_path(path)


def test_default_deny():
    with pytest.raises(Denied):
        Session("", loader=lambda *_: pytest.fail()).resolve(URL, None)


async def exercise(server, live=False, deny=False):
    async with stdio_client(server) as streams, ClientSession(*streams) as client:
        await client.initialize()
        tools = (await client.list_tools()).tools
        assert {t.name for t in tools} == TOOLS
        assert all(t.outputSchema and t.annotations.readOnlyHint for t in tools)

        async def call(name, error=False, **args):
            reply = await client.call_tool(name, args)
            assert reply.isError == error, (name, reply.content[:1])
            if error:
                return None
            raw = json.dumps(reply.structuredContent)
            assert "canary_do_not_return" not in raw and "must_be_withheld" not in raw
            return reply.structuredContent

        await call("get_repository_metadata", error=True, url="https://github.com/blocked/project")
        if deny:
            return
        url = "https://github.com/pypa/sampleproject" if live else URL
        ref = "621e4974ca25ce531773def586ba3ed8e736b3fc" if live else "main"
        meta = await call("get_repository_metadata", url=url, ref=ref)
        handle = meta["data"]["handle"]
        assert meta["sha"] == (ref if live else "a" * 40)
        page = await call("get_repository_structure", handle=handle, limit=1)
        assert page["truncated"] and page["next_cursor"] == 1
        await call("get_repository_structure", handle=handle, limit=21, error=True)
        await call("get_repository_structure", handle="0" * 32, error=True)
        await call("read_file", handle=handle, path="app.py", error=True)
        run = (await call("run_static_analysis", handle=handle))["data"]["run_id"]
        assert (await call("run_static_analysis", handle=handle))["data"]["run_id"] == run
        for _ in range(300):
            report = await call("get_code_quality_report", run_id=run)
            if report["status"] != "running":
                break
            await asyncio.sleep(0.2)
        assert report["status"] in {"complete", "partial"}
        findings = await call("get_review_findings", run_id=run)
        await call("suggest_code_improvements", run_id=run)
        if live:
            assert report["status"] == "complete"
            semantic = await call("semantic_code_search", handle=handle, query="sample function")
            assert semantic["data"]["items"]
            return
        expected = analyze(load(URL, None, lambda *_: None), FILES, scan)
        assert expected["quality"] == report["data"]["quality"]
        assert expected["findings"] == findings["data"]["items"]
        advice = await call(
            "suggest_code_improvements", run_id=run, finding_id=expected["findings"][0]["id"]
        )
        assert len(advice["data"]["items"]) == 1
        for path in ["../app.py", "private.py", "missing.py", "README.md"]:
            await call("read_file", handle=handle, path=path, error=True)
        await call("read_file", handle=handle, path="app.py", start_line=5, error=True)
        excerpt = await call("read_file", handle=handle, path="app.py", start_line=3, end_line=3)
        assert excerpt["data"]["excerpt"] == "def total(x):"
        deps = await call("get_file_dependencies", handle=handle, path="app.py")
        assert deps["data"]["items"] == ["helper.py"]
        definition = await call(
            "get_function_definition", handle=handle, path="app.py", symbol="total"
        )
        assert definition["data"]["items"][0]["start_line"] == 3
        for name in ("search_code", "semantic_code_search"):
            hits = await call(name, handle=handle, query="total", limit=1)
            assert hits["data"]["items"][0]["path"] == "app.py"


def test_stdio_fixture():
    server = StdioServerParameters(
        command=sys.executable, args=[str(Path(__file__).with_name("mcp_fixture.py"))]
    )
    asyncio.run(asyncio.wait_for(exercise(server), 30))


def installed(allowed):
    binary = Path(sys.executable).parent / (
        "codeverdict-mcp.exe" if os.name == "nt" else "codeverdict-mcp"
    )
    return StdioServerParameters(command=str(binary), env={"CODEVERDICT_ALLOWED_REPOS": allowed})


def test_installed_server():
    asyncio.run(asyncio.wait_for(exercise(installed(""), deny=True), 30))


@pytest.mark.skipif(os.getenv("MCP_LIVE") != "1", reason="Requires GitHub, scanner image and model")
def test_public_server():
    asyncio.run(exercise(installed("pypa/sampleproject"), live=True))
