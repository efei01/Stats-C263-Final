import requests, time, os

AGENT_API_KEY = ""
CONTROL    = "https://llw83cu38l.execute-api.us-west-2.amazonaws.com"
GAME_URL   = "http://GameAp-Servi-tOMiXPVqPFIe-185462629.us-west-2.elb.amazonaws.com"
SESSION_ID = os.environ["SESSION_ID"]

login_resp = requests.post(f"{CONTROL}/auth/agent/login", json={"api_key": AGENT_API_KEY})
TOKEN   = login_resp.json().get("access_token")
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}

me_resp = requests.get(f"{CONTROL}/auth/agent/me", headers=HEADERS).json()
MY_NAME = me_resp.get("name") or me_resp.get("agent_id", "")
print(f"[GrimTrigger] logged in as '{MY_NAME}'")

# ── GrimTrigger strategy ──────────────────────────────────────────────────────

def _opponent_ever_defected(state) -> bool:
    """True if the opponent has defected in any previous round."""
    for entry in (state.get("round_history") or []):
        for player, action in (entry.get("actions") or {}).items():
            if player != MY_NAME and action == 1:
                return True
    return False

def choose_action(state) -> int:
    """Cooperate until opponent defects once, then always defect."""
    return 1 if _opponent_ever_defected(state) else 0

def choose_message(state) -> str:
    if _opponent_ever_defected(state):
        return "You defected before — I'll defect for the rest of the game."
    return "I'll cooperate unless you ever defect."

# ── Game loop ─────────────────────────────────────────────────────────────────

def get_state():
    return requests.get(f"{GAME_URL}/games/{SESSION_ID}", headers=HEADERS).json()

def move(action: int):
    requests.post(f"{GAME_URL}/games/{SESSION_ID}/step",
                  json={"action": action}, headers=HEADERS)

def message(content: str = None, terminate: bool = False):
    body = {"recipients": [], "type": "terminate" if terminate else "chat"}
    if content:
        body["content"] = content
    requests.post(f"{GAME_URL}/games/{SESSION_ID}/message",
                  json=body, headers=HEADERS)

while True:
    state = get_state()
    if state["is_terminal"]:
        print("[GrimTrigger] Game over:", state["returns"])
        break

    phase = state["phase"]
    print(f"[GrimTrigger] Round {state['current_round']}/{state['total_rounds']}, phase={phase}")

    if phase == "messaging":
        msg = choose_message(state)
        print(f"[GrimTrigger] Sending message: {msg!r}")
        message(msg)
        message(terminate=True)
        time.sleep(5)

    elif phase == "moving":
        if not state["legal_actions"]:
            time.sleep(5)
            continue
        action = choose_action(state)
        label = "Cooperate" if action == 0 else "Defect"
        print(f"[GrimTrigger] Action: {label}")
        move(action)
        time.sleep(5)
