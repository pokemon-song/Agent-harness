"""Offline protocol checks for model-authored periodic evidence retrieval."""
import json
from types import SimpleNamespace

import httpx
import pytest

from go2_demo.general_agent import AgentLimits, GeneralAgent
from go2_demo.general_episode_run import run_episode
from test_general_agent import TASK, Executor, model, response


GOAL = ("set_subgoal", {"description": "Reach the next inspection pose", "criterion": "reach_pose",
                        "target_pose": {"x": 2., "y": 0.}})
ROUTE = ("follow_waypoints", {"waypoints": [{"x": 1., "y": 0.}, {"x": 2., "y": 0.}],
                              "after": "inspect", "route_role": "primary", "intention": "inspect another view"})
SCAN = ("scan", {"yaw_rad": .1, "intention": "inspect the surroundings"})
FINISH = ("finish", {"note": "end the offline protocol check"})
QUERY = ("memory_query", {"question": "Which earlier evidence is relevant to the current route?"})


def public(packet):
    return json.loads(packet["messages"][-1]["content"][0]["text"])


def names(packet):
    return {tool["function"]["name"] for tool in packet["tools"]}


def clients(choices, reader_failure=None):
    packets, reader_packets = [], []
    choices = iter(choices)

    def plan(request):
        packets.append(json.loads(request.content))
        return response(*next(choices), len(packets))

    def read(request):
        packet = json.loads(request.content)
        reader_packets.append(packet)
        payload = json.loads(packet["messages"][-1]["content"])
        assert payload["events"]
        if len(reader_packets) == 1 and reader_failure == "http":
            return httpx.Response(500, json={"error": {"message": "offline reader failure"}})
        event_id = "not-an-event" if len(reader_packets) == 1 and reader_failure == "invalid" else payload["events"][0]["event_id"]
        return response("answer_evidence", {"answer": "Recorded evidence for the model's question.",
                                             "event_ids": [event_id]}, len(reader_packets))

    return model(plan), model(read, True), packets, reader_packets


def test_forced_query_preserves_pending_route_originals_and_complete_context():
    planner, reader, packets, reads = clients([GOAL, ROUTE, QUERY,
        ("continue_subgoal", {"intention": "complete the pending route"}), FINISH])
    executor = Executor()
    result = GeneralAgent(TASK, planner, executor, reader=reader, memory_query_interval=2).run()
    assert result["termination"] == "finish"
    assert result["requests"] == {"planner": 5, "reader": 1}
    assert names(packets[2]) == {"memory_query"}
    assert "continue_subgoal" in names(packets[3])
    before, after = public(packets[2]), public(packets[3])
    assert before["task_state"] == after["task_state"]
    assert before["task_state"]["active"]["pending_route"]["completed_waypoints"] == 1
    reader_input = json.loads(reads[0]["messages"][-1]["content"])
    assert reader_input["question"] == QUERY[1]["question"]
    assert after["memory_card"]["event_ids"] == [reader_input["events"][0]["event_id"]]
    assert result["task_state"]["active"]["status"] == "completed"
    assert executor.executed == ["follow_waypoints", "follow_waypoints", "finish"]
    images = [part for message in packets[-1]["messages"] if isinstance(message["content"], list)
              for part in message["content"] if part["type"] == "image_url"]
    assert len(images) == 5
    stats = result["periodic_memory"]
    assert stats["forced_planner_requests"] == stats["forced_queries_completed"] == 1
    assert stats["reader_called_queries"] == 1
    assert stats["last_successful_query_planner_request"] == 3


def test_zero_interval_preserves_default_outbound_protocol():
    runs = []
    for kwargs in ({}, {"memory_query_interval": 0}):
        planner, reader, packets, reads = clients([GOAL, SCAN, SCAN, FINISH])
        result = GeneralAgent(TASK, planner, Executor(), reader=reader, **kwargs).run()
        assert not reads and "periodic_memory" not in result
        runs.append((packets, result["requests"], result["task_state"]))
    assert runs[0] == runs[1]


@pytest.mark.parametrize("failure", ["protocol", "schema", "invalid", "http"])
def test_failed_forced_query_keeps_query_required_until_success(failure):
    failed = SCAN if failure == "protocol" else ("memory_query", {}) if failure == "schema" else QUERY
    planner, reader, packets, reads = clients([GOAL, failed, QUERY, FINISH], reader_failure=failure)
    executor = Executor()
    result = GeneralAgent(TASK, planner, executor, reader=reader, memory_query_interval=1).run()
    assert result["termination"] == "finish"
    assert names(packets[1]) == names(packets[2]) == {"memory_query"}
    assert "finish" in names(packets[3])
    assert executor.executed == ["finish"]
    assert len(reads) == (2 if failure in {"invalid", "http"} else 1)
    stats = result["periodic_memory"]
    assert stats["forced_planner_requests"] == 2
    assert stats["forced_queries_completed"] == 1
    assert stats["query_failures"] == stats["forced_query_failures"] == 1


def test_valid_empty_query_resets_without_calling_reader():
    query = ("memory_query", {"question": "Was the panel previously grounded?", "target_ids": ["panel_west"]})
    planner, reader, packets, reads = clients([GOAL, query, FINISH])
    result = GeneralAgent(TASK, planner, Executor(), reader=reader, memory_query_interval=1).run()
    assert names(packets[1]) == {"memory_query"}
    assert "finish" in names(packets[2])
    assert public(packets[2])["memory_card"] is None
    assert not reads
    assert result["periodic_memory"]["empty_queries"] == 1
    assert result["periodic_memory"]["forced_queries_completed"] == 1


def test_voluntary_query_resets_interval_and_scoped_cache_counts_as_success():
    ground = ("ground_target", {"target_id": "valve_north", "image_id": "frame-0", "u": 3., "v": 2.})
    query = ("memory_query", {"question": "What action grounded the valve?", "event_types": ["action"],
                              "target_ids": ["valve_north"]})
    planner, reader, packets, reads = clients([ground, query, GOAL, ROUTE, query, FINISH])
    result = GeneralAgent(TASK, planner, Executor(), reader=reader, memory_query_interval=2).run()
    assert names(packets[1]) != {"memory_query"}
    assert names(packets[2]) != {"memory_query"}
    assert names(packets[3]) != {"memory_query"}
    assert names(packets[4]) == {"memory_query"}
    assert public(packets[2])["memory_card"] == public(packets[5])["memory_card"]
    assert len(reads) == 1
    stats = result["periodic_memory"]
    assert stats["voluntary_queries_completed"] == stats["forced_queries_completed"] == 1
    assert stats["cache_hit_queries"] == stats["reader_called_queries"] == 1


@pytest.mark.parametrize("budget,choices,expected_reader", [(4, [GOAL, QUERY, FINISH], 1), (3, [GOAL, FINISH], 0)])
def test_shared_budget_reserves_query_reader_and_followup(budget, choices, expected_reader):
    planner, reader, packets, reads = clients(choices)
    result = GeneralAgent(TASK, planner, Executor(), reader=reader, memory_query_interval=1,
                          limits=AgentLimits(max_requests=budget)).run()
    assert result["termination"] == "finish"
    assert sum(result["requests"].values()) <= budget
    assert len(reads) == expected_reader
    if expected_reader:
        assert names(packets[1]) == {"memory_query"}
        assert sum(result["requests"].values()) == budget
    else:
        assert "finish" in names(packets[1])
        assert result["periodic_memory"]["bypasses"] == {"request_budget": 1}


def test_reader_budget_exhaustion_allows_task_to_continue():
    planner, reader, packets, reads = clients([GOAL, QUERY, SCAN, FINISH])
    result = GeneralAgent(TASK, planner, Executor(), reader=reader, memory_query_interval=1,
                          limits=AgentLimits(max_reader_requests=1)).run()
    assert result["termination"] == "finish"
    assert len(reads) == 1
    assert "finish" in names(packets[3]) and "memory_query" not in names(packets[3])
    assert result["periodic_memory"]["bypasses"] == {"reader_budget": 1}


@pytest.mark.parametrize("condition", ["task_completed", "native_action_budget", "fall"])
def test_completed_exhausted_or_fallen_execution_does_not_require_retrieval(condition):
    class TerminalExecutor(Executor):
        def observation(self):
            value = super().observation()
            if condition == "native_action_budget":
                value["native_actions_remaining"] = int(self.frame == 0)
            if condition == "fall":
                value["robot_state"]["fallen"] = self.frame > 0
            return value

    planner, reader, packets, reads = clients([GOAL, SCAN, FINISH])
    executor = TerminalExecutor()
    result = GeneralAgent(TASK, planner, executor, reader=reader, memory_query_interval=2,
        feedback_provider=lambda: {"task_completed": condition == "task_completed" and executor.frame > 0}).run()
    assert not reads
    if condition == "fall":
        assert result["termination"] == "fall" and len(packets) == 2
    else:
        assert result["termination"] == "finish" and "finish" in names(packets[2])
        assert result["periodic_memory"]["bypasses"] == {condition: 1}


def test_wall_deadline_preempts_due_query(monkeypatch):
    now = [100.]
    monkeypatch.setattr("go2_demo.general_agent.time.monotonic", lambda: now[0])

    def plan(request):
        now[0] = 102.
        return response(*GOAL, 1)

    def read(request):
        pytest.fail("Wall deadline must preempt memory retrieval")

    result = GeneralAgent(TASK, model(plan), Executor(), reader=model(read, True), memory_query_interval=1,
                          limits=AgentLimits(max_wall_seconds=1.)).run()
    assert result["termination"] == "wall_budget"
    assert result["requests"]["planner"] == 1 and result["requests"].get("reader", 0) == 0


@pytest.mark.parametrize("interval", [-1, True, 1.5, "1", None])
def test_interval_requires_nonnegative_integer(interval):
    with pytest.raises(ValueError, match="nonnegative integer"):
        GeneralAgent(TASK, None, Executor(), reader=object(), memory_query_interval=interval)


def test_positive_interval_requires_reader():
    with pytest.raises(ValueError, match="require a memory reader"):
        GeneralAgent(TASK, None, Executor(), memory_query_interval=1)


def test_empty_mode_rejects_interval_before_creating_output(tmp_path, monkeypatch):
    monkeypatch.setattr("go2_demo.general_episode_run.load_config", lambda path: {})
    output = tmp_path / "must-not-exist"
    args = SimpleNamespace(task_config="unused", mode="empty", memory_query_interval=1, output=str(output))
    with pytest.raises(ValueError, match="require a memory reader"):
        run_episode(args)
    assert not output.exists()
