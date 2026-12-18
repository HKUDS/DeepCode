import asyncio
import json

from workflows.agents.code_implementation_agent import CodeImplementationAgent


def test_read_file_missing_path_with_memory_enabled():
    agent = CodeImplementationAgent(mcp_agent=None)
    agent.set_memory_agent(object())
    call = {"id": "read-1", "name": "read_file", "input": {}}
    results = asyncio.run(agent.execute_tool_calls([call]))

    assert results[0]["tool_id"] == "read-1"
    assert json.loads(results[0]["result"]) == {
        "status": "error",
        "message": "file_path parameter is required",
    }
