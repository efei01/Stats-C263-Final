import json
try:
    from openai import OpenAI
except ImportError:
    OpenAI = None
from build_prompt import build_prompt

ACTION_FROM_DECISION = {"cooperate": 0, "defect": 1}
DECISION_FROM_ACTION = {value: key for key, value in ACTION_FROM_DECISION.items()}


def parse_decision_response(response_text: str) -> dict:
    response_text = response_text.strip()

    if not response_text:
        raise ValueError("Model response was empty.")

    if response_text.startswith("```"):
        lines = response_text.splitlines()
        if len(lines) >= 3 and lines[0].startswith("```") and lines[-1].startswith("```"):
            response_text = "\n".join(lines[1:-1]).strip()

    try:
        payload = json.loads(response_text)
    except json.JSONDecodeError:
        start = response_text.find("{")
        end = response_text.rfind("}")
        if start == -1 or end == -1 or start >= end:
            raise ValueError("Model response did not contain a JSON object.")
        payload = json.loads(response_text[start:end + 1])

    if not isinstance(payload, dict):
        raise ValueError("Model response must be a JSON object.")

    reasoning = payload.get("reasoning", "")
    decision = payload.get("decision")

    if not isinstance(reasoning, str):
        raise ValueError("Model response field 'reasoning' must be a string.")

    if not isinstance(decision, str) or decision.strip().lower() not in ACTION_FROM_DECISION:
        raise ValueError("Model response field 'decision' must be 'cooperate' or 'defect'.")

    return {
        "reasoning": reasoning.strip(),
        "decision": decision.strip().lower(),
    }


class PrisonerAgent:
    def __init__(self, api_key: str, model: str = "gpt-4o-mini", base_url: str = None, verbose: bool = False):
        if OpenAI is None:
            raise ImportError("openai package is required. Install with: pip install openai")

        client_args = {"api_key": api_key}
        if base_url is not None:
            client_args["base_url"] = base_url

        self.client = OpenAI(**client_args)
        self.model = model
        self.verbose = verbose

    def _print_prompt(self, messages: list) -> None:
        print(f"\n{'='*72}")
        print("  PROMPT SENT TO MODEL")
        print(f"{'='*72}")
        for msg in messages:
            print(f"\n[{msg['role'].upper()}]\n{msg['content']}")
        print(f"\n{'-'*72}")

    def choose_action(self, state) -> int:
        legal_actions = state.get("legal_actions") or []
        if not legal_actions:
            raise ValueError("No legal actions available for PrisonerAgent.")

        fallback_action = 0 if 0 in legal_actions else legal_actions[0]

        messages = build_prompt(state, legal_actions)

        if self.verbose:
            self._print_prompt(messages)

        request_kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_completion_tokens": 300,
        }

        try:
            try:
                response = self.client.chat.completions.create(
                    response_format={"type": "json_object"},
                    **request_kwargs,
                )
            except Exception:
                response = self.client.chat.completions.create(**request_kwargs)

            raw_content = response.choices[0].message.content or ""

            if self.verbose:
                print(f"\n[RAW RESPONSE]\n{raw_content}")

            payload = parse_decision_response(raw_content)
            action = ACTION_FROM_DECISION[payload["decision"]]

            if self.verbose:
                print(f"\n[REASONING] {payload['reasoning']}")
                print(f"[DECISION]  {payload['decision'].upper()}  (action={action})")
                print(f"{'='*72}\n")

            if action not in legal_actions:
                return fallback_action

            return action
        except Exception as e:
            if self.verbose:
                print(f"\n[ERROR in choose_action] {e}")
                print(f"{'='*72}\n")
            return fallback_action