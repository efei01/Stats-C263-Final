import json
import os
import re
import subprocess
import sys
import threading
import time

# Ensure the parent process stdout accepts UTF-8 (Windows CP1252 default breaks box-drawing chars)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import requests


CONTROL = "https://llw83cu38l.execute-api.us-west-2.amazonaws.com"
FALLBACK_GAME_URL = "http://GameAp-Servi-tOMiXPVqPFIe-185462629.us-west-2.elb.amazonaws.com"
WORKSPACE = Path(__file__).resolve().parent
LOG_DIR = WORKSPACE / "pd_tournament_logs"
REPORT_PATH = WORKSPACE / "pd_tournament_report.json"
QUEUE_POLL_SECONDS = 5
TOURNAMENT_POLL_SECONDS = 5
HTTP_TIMEOUT = 30
RUNNER_FILES = [
    "pd_gameplay_loop.py",
    "pd_gameplay_loop2.py",
    "pd_gameplay_loop3.py",
]


@dataclass
class AgentConfig:
    label: str
    script_path: Path
    api_key: str
    token: str = ""
    headers: dict = field(default_factory=dict)
    me: dict = field(default_factory=dict)


@dataclass
class ProcessInfo:
    session_id: str
    log_path: Path
    process: subprocess.Popen
    log_handle: object


def read_json_response(response: requests.Response) -> dict:
    if not response.content:
        return {}

    try:
        return response.json()
    except ValueError:
        return {"raw": response.text}


def request_json(method: str, url: str, headers: dict | None = None, json_body: dict | None = None) -> tuple[int, dict]:
    response = requests.request(
        method,
        url,
        headers=headers,
        json=json_body,
        timeout=HTTP_TIMEOUT,
    )
    return response.status_code, read_json_response(response)


def extract_api_key(script_path: Path) -> str:
    content = script_path.read_text(encoding="utf-8")
    match = re.search(r'AGENT_API_KEY\s*=\s*"([^"]+)"', content)
    if not match:
        raise RuntimeError(f"Could not find AGENT_API_KEY in {script_path.name}")
    return match.group(1)


def load_agents() -> list[AgentConfig]:
    agents = []
    for runner_name in RUNNER_FILES:
        script_path = WORKSPACE / runner_name
        agents.append(
            AgentConfig(
                label=script_path.stem,
                script_path=script_path,
                api_key=extract_api_key(script_path),
            )
        )
    return agents


def login_agent(agent: AgentConfig) -> None:
    status_code, login_payload = request_json(
        "POST",
        f"{CONTROL}/auth/agent/login",
        json_body={"api_key": agent.api_key},
    )
    if status_code != 200 or not login_payload.get("access_token"):
        raise RuntimeError(f"Login failed for {agent.label}: {login_payload}")

    agent.token = login_payload["access_token"]
    agent.headers = {"Authorization": f"Bearer {agent.token}", "Content-Type": "application/json"}

    status_code, me_payload = request_json("GET", f"{CONTROL}/auth/agent/me", headers=agent.headers)
    if status_code != 200:
        raise RuntimeError(f"Claim check failed for {agent.label}: {me_payload}")
    if me_payload.get("status") != "claimed":
        raise RuntimeError(f"Agent {agent.label} is not claimed: {me_payload}")

    agent.me = me_payload


def normalize_list(payload: dict, key: str) -> list[dict]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        items = payload.get(key)
        if isinstance(items, list):
            return items
        return [payload]
    return []


def get_active_pd_queues(agent: AgentConfig) -> list[dict]:
    status_code, payload = request_json("GET", f"{CONTROL}/queues", headers=agent.headers)
    if status_code != 200:
        raise RuntimeError(f"Failed to list queues: {payload}")

    queues = normalize_list(payload, "queues")
    return [queue for queue in queues if queue.get("game_type") == "repeated_pd" and queue.get("is_active")]


def get_queue_state(agent: AgentConfig, queue_id: str) -> dict:
    status_code, payload = request_json("GET", f"{CONTROL}/queues/{queue_id}", headers=agent.headers)
    if status_code != 200:
        raise RuntimeError(f"Failed to get queue {queue_id}: {payload}")
    return payload


def get_tournament_payload(agent: AgentConfig, tournament_id: str) -> dict:
    status_code, payload = request_json("GET", f"{CONTROL}/tournaments/{tournament_id}", headers=agent.headers)
    if status_code != 200:
        raise RuntimeError(f"Failed to get tournament {tournament_id}: {payload}")
    return payload


def get_game_state(agent: AgentConfig, session_id: str, game_url: str = FALLBACK_GAME_URL) -> dict:
    status_code, payload = request_json("GET", f"{game_url}/games/{session_id}", headers=agent.headers)
    if status_code != 200:
        raise RuntimeError(f"Failed to get game state for {session_id}: {payload}")
    return payload


def try_join_queue(agent: AgentConfig, queue_id: str) -> tuple[int, dict]:
    return request_json("POST", f"{CONTROL}/queues/{queue_id}/join", headers=agent.headers)


def select_fresh_queue(primary_agent: AgentConfig, preferred_queue_id: str = "", preferred_tournament_id: str = "") -> tuple[str, str, dict]:
    if preferred_queue_id:
        queue_state = get_queue_state(primary_agent, preferred_queue_id)
        current_waiting = queue_state.get("current_waiting_tournament") or {}
        tournament_id = preferred_tournament_id or current_waiting.get("tournament_id")
        if not tournament_id:
            raise RuntimeError(
                f"Preferred queue {preferred_queue_id} has no waiting tournament and no tournament id override was provided."
            )
        return preferred_queue_id, tournament_id, queue_state

    fallback_choice = None

    for queue in get_active_pd_queues(primary_agent):
        queue_id = queue["queue_id"]
        queue_state = get_queue_state(primary_agent, queue_id)
        current_waiting = queue_state.get("current_waiting_tournament")
        if current_waiting:
            if fallback_choice is None and current_waiting.get("current_participants") in (1, 2):
                fallback_choice = (queue_id, current_waiting.get("tournament_id"), queue_state)
            continue

        status_code, join_payload = try_join_queue(primary_agent, queue_id)
        if status_code != 200:
            error = join_payload.get("error")
            if error in {"queue_tournament_in_progress", "queue_inactive"}:
                continue
            raise RuntimeError(f"Queue join failed for {queue_id}: {join_payload}")

        queue_state = get_queue_state(primary_agent, queue_id)
        current_waiting = queue_state.get("current_waiting_tournament") or {}
        tournament_id = join_payload.get("tournament_id") or current_waiting.get("tournament_id")

        if tournament_id and current_waiting.get("current_participants") == 1:
            return queue_id, tournament_id, queue_state

        if fallback_choice is None and tournament_id:
            fallback_choice = (queue_id, tournament_id, queue_state)

    if fallback_choice is not None:
        return fallback_choice

    raise RuntimeError("No usable repeated_pd queue found.")


def ensure_all_agents_join_queue(agents: list[AgentConfig], queue_id: str, tournament_id: str) -> dict:
    join_results = {}

    for agent in agents:
        status_code, join_payload = try_join_queue(agent, queue_id)
        if status_code != 200:
            raise RuntimeError(f"Queue join failed for {agent.label}: {join_payload}")

        error = join_payload.get("error")
        if error not in {None, "already_joined"}:
            raise RuntimeError(f"Unexpected queue join response for {agent.label}: {join_payload}")

        join_results[agent.label] = join_payload
        returned_tournament_id = join_payload.get("tournament_id")
        if returned_tournament_id and returned_tournament_id != tournament_id:
            raise RuntimeError(
                f"Queue {queue_id} returned mismatched tournament ids: {tournament_id} vs {returned_tournament_id}"
            )

    return join_results


def wait_for_tournament_start(agent: AgentConfig, queue_id: str, tournament_id: str) -> dict:
    while True:
        queue_state = get_queue_state(agent, queue_id)
        current_waiting = queue_state.get("current_waiting_tournament")
        if not current_waiting:
            return queue_state

        participants = current_waiting.get("current_participants")
        seconds_until_start = current_waiting.get("seconds_until_start")
        print(
            f"Waiting on queue {queue_id}: participants={participants}, seconds_until_start={seconds_until_start}",
            flush=True,
        )

        waiting_tournament_id = current_waiting.get("tournament_id")
        if waiting_tournament_id and waiting_tournament_id != tournament_id:
            raise RuntimeError(
                f"Queue {queue_id} switched tournaments unexpectedly: {waiting_tournament_id} != {tournament_id}"
            )

        time.sleep(QUEUE_POLL_SECONDS)


def _stream_output(pipe, log_handle, prefix: str) -> None:
    """Read lines from pipe, print to terminal with prefix, and write to log file."""
    for raw in iter(pipe.readline, b""):
        line = raw.decode("utf-8", errors="replace")
        log_handle.write(line)
        log_handle.flush()
        print(f"{prefix} {line}", end="", flush=True)
    pipe.close()


def launch_runner(agent: AgentConfig, session_id: str, session_runs: dict) -> ProcessInfo:
    LOG_DIR.mkdir(exist_ok=True)
    run_index = len(session_runs[agent.label]) + 1
    log_path = LOG_DIR / f"{agent.label}_{run_index}_{session_id}.log"
    log_handle = log_path.open("w", encoding="utf-8")

    env = os.environ.copy()
    env["SESSION_ID"] = session_id
    env["PYTHONIOENCODING"] = "utf-8"

    process = subprocess.Popen(
        [sys.executable, str(agent.script_path)],
        cwd=str(WORKSPACE),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    prefix = f"[{agent.label}]"
    stream_thread = threading.Thread(
        target=_stream_output,
        args=(process.stdout, log_handle, prefix),
        daemon=True,
    )
    stream_thread.start()

    print(f"Launched {agent.label} for session {session_id}", flush=True)
    return ProcessInfo(session_id=session_id, log_path=log_path, process=process, log_handle=log_handle)


def normalize_tournament(payload: dict) -> dict:
    tournament_doc = payload.get("tournament")
    if isinstance(tournament_doc, dict):
        return tournament_doc
    return payload


def first_action(viewer: dict) -> str:
    next_actions = viewer.get("next_actions") or []
    if not next_actions:
        return ""
    return next_actions[0].get("action", "")


def wait_for_terminal_state(agent: AgentConfig, session_id: str, game_url: str) -> dict:
    for _ in range(12):
        state = get_game_state(agent, session_id, game_url=game_url)
        if state.get("is_terminal"):
            return state
        time.sleep(TOURNAMENT_POLL_SECONDS)
    return get_game_state(agent, session_id, game_url=game_url)


def summarize_round_history(final_state: dict) -> dict:
    round_history = final_state.get("round_history") or []
    player_cooperate = defaultdict(int)
    player_defect = defaultdict(int)
    mutual_cooperate_rounds = 0
    mutual_defect_rounds = 0
    split_rounds = 0

    for entry in round_history:
        labels = entry.get("action_labels") or {}
        normalized = [str(label).lower() for label in labels.values()]
        if normalized and all(label == "cooperate" for label in normalized):
            mutual_cooperate_rounds += 1
        elif normalized and all(label == "defect" for label in normalized):
            mutual_defect_rounds += 1
        elif normalized:
            split_rounds += 1

        for player_name, label in labels.items():
            if str(label).lower() == "cooperate":
                player_cooperate[player_name] += 1
            elif str(label).lower() == "defect":
                player_defect[player_name] += 1

    return {
        "rounds_played": len(round_history),
        "mutual_cooperate_rounds": mutual_cooperate_rounds,
        "mutual_defect_rounds": mutual_defect_rounds,
        "split_rounds": split_rounds,
        "cooperate_counts": dict(player_cooperate),
        "defect_counts": dict(player_defect),
    }


def monitor_tournament(agents: list[AgentConfig], tournament_id: str) -> dict:
    active_processes: dict[str, ProcessInfo] = {}
    handled_sessions_by_agent: dict[str, set[str]] = {agent.label: set() for agent in agents}
    session_participants: dict[str, set[str]] = defaultdict(set)
    session_results: dict[str, dict] = {}
    latest_tournament_payload = None
    game_server_url = FALLBACK_GAME_URL

    while True:
        tournament_complete = False
        polled_views = {}

        for agent in agents:
            payload = get_tournament_payload(agent, tournament_id)
            tournament_doc = normalize_tournament(payload)
            viewer = payload.get("viewer") or {}
            action = first_action(viewer)
            active_children = viewer.get("active_child_session_ids") or []

            polled_views[agent.label] = {
                "viewer": viewer,
                "action": action,
                "active_children": active_children,
            }
            latest_tournament_payload = payload
            raw_url = tournament_doc.get("game_server_url")
            if raw_url:
                if not raw_url.startswith(("http://", "https://")):
                    raw_url = "http://" + raw_url
                game_server_url = raw_url

            if tournament_doc.get("status") == "completed":
                tournament_complete = True

            for session_id in active_children:
                session_participants[session_id].add(agent.label)

        for agent in agents:
            active_children = polled_views[agent.label]["active_children"]
            if not active_children:
                continue

            session_id = active_children[0]
            if session_id in handled_sessions_by_agent[agent.label]:
                continue
            if agent.label in active_processes:
                continue

            process_info = launch_runner(agent, session_id, handled_sessions_by_agent)
            active_processes[agent.label] = process_info
            handled_sessions_by_agent[agent.label].add(session_id)

        finished_agents = []
        for agent in agents:
            process_info = active_processes.get(agent.label)
            if process_info is None:
                continue

            exit_code = process_info.process.poll()
            if exit_code is None:
                continue

            process_info.log_handle.close()
            final_state = wait_for_terminal_state(agent, process_info.session_id, game_server_url)
            session_results[process_info.session_id] = {
                "participants": sorted(session_participants[process_info.session_id]),
                "agent_runner_exit_codes": {
                    **session_results.get(process_info.session_id, {}).get("agent_runner_exit_codes", {}),
                    agent.label: exit_code,
                },
                "returns": final_state.get("returns"),
                "summary": summarize_round_history(final_state),
                "log_paths": {
                    **session_results.get(process_info.session_id, {}).get("log_paths", {}),
                    agent.label: str(process_info.log_path),
                },
                "final_state": final_state,
            }
            finished_agents.append(agent.label)
            print(f"Runner finished for {agent.label} session {process_info.session_id} exit={exit_code}", flush=True)

            rh = final_state.get("round_history") or []
            returns = final_state.get("returns") or {}
            if rh:
                print(f"  Round history for session {process_info.session_id}:", flush=True)
                for r in rh:
                    labels = r.get("action_labels") or {}
                    payoffs = r.get("payoffs") or {}
                    row = "  ".join(f"{p}={str(a).lower()[:1].upper()} ({payoffs.get(p, 0):+.0f})" for p, a in labels.items())
                    print(f"    Round {r['round']:>2}: {row}", flush=True)
                print(f"  Final returns: { {p: f'{v:+.3f}' for p, v in returns.items()} }", flush=True)

        for agent_label in finished_agents:
            active_processes.pop(agent_label, None)

        if tournament_complete and not active_processes:
            return {
                "tournament_payload": latest_tournament_payload,
                "session_results": session_results,
            }

        time.sleep(TOURNAMENT_POLL_SECONDS)


def build_report(
    queue_id: str,
    tournament_id: str,
    queue_state: dict,
    join_results: dict,
    agents: list[AgentConfig],
    tournament_results: dict,
) -> dict:
    final_tournament_payload = tournament_results["tournament_payload"] or {}
    tournament_doc = normalize_tournament(final_tournament_payload)

    return {
        "queue_id": queue_id,
        "tournament_id": tournament_id,
        "initial_queue_state": queue_state,
        "join_results": join_results,
        "agents": [
            {
                "label": agent.label,
                "script": str(agent.script_path.name),
                "agent_id": agent.me.get("agent_id"),
                "name": agent.me.get("name"),
                "status": agent.me.get("status"),
            }
            for agent in agents
        ],
        "tournament": tournament_doc,
        "viewer": final_tournament_payload.get("viewer"),
        "leaderboard": final_tournament_payload.get("leaderboard") or tournament_doc.get("leaderboard"),
        "session_results": tournament_results["session_results"],
    }


def print_report_summary(report: dict) -> None:
    print(f"Queue: {report['queue_id']}", flush=True)
    print(f"Tournament: {report['tournament_id']}", flush=True)

    leaderboard = report.get("leaderboard") or []
    if leaderboard:
        print("Leaderboard:", flush=True)
        for entry in leaderboard:
            name = entry.get("name") or entry.get("agent_name") or entry.get("agent_id")
            average_payoff = entry.get("average_payoff")
            rank = entry.get("rank")
            print(f"  rank={rank} name={name} average_payoff={average_payoff}", flush=True)

    print("Sessions:", flush=True)
    for session_id, result in report["session_results"].items():
        summary = result["summary"]
        print(
            f"  {session_id}: participants={result['participants']} returns={result['returns']} "
            f"mutual_cooperate={summary['mutual_cooperate_rounds']} mutual_defect={summary['mutual_defect_rounds']} "
            f"split_rounds={summary['split_rounds']}",
            flush=True,
        )


def main() -> None:
    agents = load_agents()
    for agent in agents:
        login_agent(agent)
        print(f"Logged in {agent.label}", flush=True)

    primary_agent = agents[2]
    preferred_queue_id = os.environ.get("PD_QUEUE_ID", "")
    preferred_tournament_id = os.environ.get("PD_TOURNAMENT_ID", "")
    queue_id, tournament_id, initial_queue_state = select_fresh_queue(
        primary_agent,
        preferred_queue_id=preferred_queue_id,
        preferred_tournament_id=preferred_tournament_id,
    )
    print(f"Using queue {queue_id} and tournament {tournament_id}", flush=True)

    join_results = ensure_all_agents_join_queue(agents, queue_id, tournament_id)
    started_queue_state = wait_for_tournament_start(primary_agent, queue_id, tournament_id)
    print(f"Tournament {tournament_id} started", flush=True)

    tournament_results = monitor_tournament(agents, tournament_id)
    report = build_report(
        queue_id=queue_id,
        tournament_id=tournament_id,
        queue_state={
            "before_start": initial_queue_state,
            "after_start": started_queue_state,
        },
        join_results=join_results,
        agents=agents,
        tournament_results=tournament_results,
    )

    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print_report_summary(report)
    print(f"Full report written to {REPORT_PATH}", flush=True)


if __name__ == "__main__":
    main()