"""Offline integration of periodic retrieval with agent-owned subgoal judgments."""

from go2_demo.general_agent import AGENT_UPDATES_PROMPT, GeneralAgent
from test_general_agent import TASK, Executor
from test_general_periodic_memory import FINISH, GOAL, ROUTE, SCAN, clients, names, public


QUERY = ("memory_query", {"question": "Which recorded actions support the current subgoal judgment?",
                           "event_types": ["action"]})
GROUND = ("ground_target", {"target_id": "valve_north", "image_id": "frame-0", "u": 3., "v": 2.})
COMPLETE = ("update_subgoal", {"goal_id": "goal-1", "status": "completed",
                                "reason": "The observed evidence satisfies this local subgoal"})


def run_agent(choices, interval):
    planner, reader, packets, reads = clients(choices)
    planner.system_prompt = AGENT_UPDATES_PROMPT
    executor = Executor()
    result = GeneralAgent(TASK, planner, executor, reader=reader, subgoal_updates="agent",
                          memory_query_interval=interval,
                          feedback_provider=lambda: {"task_completed": False}).run()
    assert result["termination"] == "finish"
    assert result["periodic_memory"]["forced_queries_completed"] == 1
    assert len(reads) == 1
    assert result["task_state"]["update_policy"] == "agent"
    assert "success" not in result
    assert public(packets[-1])["observation"]["task_feedback"]["task_completed"] is False
    return result, executor, packets


def test_interval_ten_query_preserves_primary_route_until_explicit_agent_progress():
    prefix = ("update_subgoal", {"goal_id": "goal-1", "status": "active",
                                 "reason": "The first route waypoint is reached", "completed_waypoints": 1})
    complete = ("update_subgoal", {"goal_id": "goal-1", "status": "completed",
                                   "reason": "The final route pose is reached", "completed_waypoints": 2,
                                   "route_done": True})
    choices = [GOAL, ROUTE, *([SCAN] * 8), QUERY, prefix,
               ("continue_subgoal", {"intention": "Follow the declared remaining route"}), complete, FINISH]
    result, executor, packets = run_agent(choices, interval=10)

    assert result["requests"] == {"planner": 15, "reader": 1}
    assert all(names(packet) != {"memory_query"} for packet in packets[:10])
    assert names(packets[10]) == {"memory_query"}
    assert "update_subgoal" in names(packets[11]) and "continue_subgoal" in names(packets[11])
    assert packets[0]["messages"][0]["content"] == AGENT_UPDATES_PROMPT

    after_motion = public(packets[2])["task_state"]
    assert after_motion["last_action"]["executor_completed_waypoints"] == 1
    assert after_motion["active"]["pending_route"]["completed_waypoints"] == 0
    assert after_motion["active"]["pending_route"]["waypoints"] == ROUTE[1]["waypoints"]
    before_query, after_query = public(packets[10]), public(packets[11])
    assert before_query["task_state"] == after_query["task_state"]
    assert before_query["task_state"]["active"]["status"] == "active"
    assert before_query["task_state"]["active"]["pending_route"]["completed_waypoints"] == 0
    assert after_query["memory_card"]["event_ids"]

    after_prefix = public(packets[12])["task_state"]["active"]
    assert after_prefix["pending_route"]["completed_waypoints"] == 1
    assert after_prefix["pending_route"]["waypoints"] == [{"x": 2., "y": 0.}]
    after_continue = public(packets[13])["task_state"]
    assert executor.xy == [2., 0.]
    assert after_continue["active"]["status"] == "active"
    assert after_continue["active"]["pending_route"]["completed_waypoints"] == 1
    assert after_continue["active"]["observed_evidence"]["criterion_supported_by_observation"] is True

    final = result["task_state"]["active"]
    assert final["status"] == "completed" and final["pending_route"] is None
    assert final["verification"]["source"] == "agent_judgment"
    assert executor.executed == ["follow_waypoints", *(["scan"] * 8), "follow_waypoints", "finish"]
    images = [part for message in packets[-1]["messages"] if isinstance(message["content"], list)
              for part in message["content"] if part["type"] == "image_url"]
    assert len(images) == 15  # Neither the query nor the judgment resets conversation history.


def test_observed_target_and_forced_query_leave_completion_to_agent():
    goal = ("set_subgoal", {"description": "Observe the valve", "criterion": "observe_target",
                            "target_id": "valve_north"})
    result, executor, packets = run_agent([goal, GROUND, QUERY, COMPLETE, FINISH], interval=2)
    assert result["requests"] == {"planner": 5, "reader": 1}
    assert names(packets[2]) == {"memory_query"}
    before, after = public(packets[2]), public(packets[3])
    assert before["observation"]["grounded_targets"][0]["valid"] is True
    assert before["task_state"]["active"]["status"] == "active"
    assert before["task_state"]["active"]["observed_evidence"]["criterion_supported_by_observation"] is True
    assert before["task_state"] == after["task_state"]
    assert "update_subgoal" in names(packets[3])
    assert result["task_state"]["active"]["status"] == "completed"
    assert result["task_state"]["active"]["verification"]["source"] == "agent_judgment"
    assert executor.executed == ["ground_target", "finish"]


def test_skill_completed_and_forced_query_do_not_complete_agent_owned_goal():
    goal = ("set_subgoal", {"description": "Approach the valve surface", "criterion": "approach_target",
                            "target_id": "valve_north", "desired_distance_m": 1.})
    approach = ("approach_target", {"target_id": "valve_north", "desired_distance_m": 1.,
                                    "intention": "Check the local standoff"})
    result, executor, packets = run_agent([GROUND, goal, approach, QUERY, COMPLETE, FINISH], interval=3)
    assert result["requests"] == {"planner": 6, "reader": 1}
    assert names(packets[3]) == {"memory_query"}
    before, after = public(packets[3]), public(packets[4])
    assert before["task_state"]["last_action"]["status"] == "skill_completed"
    assert before["task_state"]["last_action"]["local_skill_confirmed"] is True
    assert before["task_state"]["active"]["status"] == "active"
    assert before["task_state"] == after["task_state"]
    assert "update_subgoal" in names(packets[4])
    assert result["task_state"]["active"]["status"] == "completed"
    assert result["task_state"]["active"]["verification"]["source"] == "agent_judgment"
    assert result["task_state"]["active"]["verification"]["independent_task_success"] is None
    assert executor.executed == ["ground_target", "approach_target", "finish"]
