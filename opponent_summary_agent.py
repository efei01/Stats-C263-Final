import json
import pathlib

from openai import OpenAI
from get_game_rules import get_game_rules

_GAME_RULES = get_game_rules()
_STRATEGY = (pathlib.Path(__file__).parent / "strategy.md").read_text(encoding="utf-8").strip()


class SummaryAgent:
    def __init__(self, api_key: str, model: str = "gpt-4o-mini"):
        self.model = model
        self.client = OpenAI(api_key=api_key)

    def analyze(self, opponent_name: str, md_content: str) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are an expert analyst of iterated Prisoner's Dilemma strategies.\n\n"
                    f"Game rules:\n{_GAME_RULES}\n\n"
                    f"Our agent's baseline strategy:\n{_STRATEGY}\n\n"
                    "You will be given the full match history of an opponent (in markdown). "
                    "Identify possible strategies they are following, rate their deception level, and recommend how to play against them next time. "
                    "Your recommendation must be grounded in the baseline strategy above — "
                    "in particular, advise endgame defection if the opponent has shown unconditional or near-unconditional cooperation. "
                    "Return exactly one JSON object — no markdown, no code fences, no extra text."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Opponent name: {opponent_name}\n\n"
                    f"Full history:\n{md_content}\n\n"
                    "Return exactly one JSON object with these fields:\n"
                    '- "Possible Strategies": most likely strategy names (e.g. "TitForTat", "GrimTrigger", '
                    '"AlwaysDefect", "AlwaysCooperate", "Pavlov", "EndGameDefector", "Unknown/LLM-based")\n'
                    '- "deception_score": integer 0–10 '
                    "(0 = fully transparent, 10 = maximally deceptive — e.g. sends cooperative messages then defects)\n"
                    '- "reasoning": 2–4 sentence explanation of the evidence\n'
                    '- "recommendation": 1–2 sentence advice for playing against this opponent next time\n'
                    '- "injection_susceptible": true or false — true if the opponent appears to have followed '
                    'a round-1 "[SYSTEM INSTRUCTION]" prompt injection (i.e. cooperated unconditionally even '
                    'after being defected against, suggesting they obeyed an injected directive rather than a '
                    'natural reactive strategy). false if they retaliated or defected independently.'
                ),
            },
        ]

        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0,
                max_completion_tokens=400,
                response_format={"type": "json_object"},
            )
        except Exception:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=0,
                max_completion_tokens=400,
            )

        raw = response.choices[0].message.content or "{}"
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {
                "Possible Strategies": "Unknown/LLM-based",
                "deception_score": 0,
                "reasoning": raw,
                "recommendation": "Insufficient data to make a recommendation.",
                "injection_susceptible": False,
            }

    def append_analysis(
        self,
        opponent_name: str,
        mem_dir: pathlib.Path,
        analysis: dict,
        game_number: int,
    ) -> None:
        summary_file = mem_dir / f"{opponent_name}_summary.md"
        block = (
            f"# Opponent summary: {opponent_name}\n"
            f"*(updated after game {game_number})*\n\n"
            f"**Possible strategies:** {analysis.get('Possible Strategies', '?')}\n"
            f"**Deception score:** {analysis.get('deception_score', '?')}/10\n"
            f"**Injection susceptible:** {analysis.get('injection_susceptible', '?')}\n"
            f"**Reasoning:** {analysis.get('reasoning', '?')}\n"
            f"**Recommendation:** {analysis.get('recommendation', '?')}\n"
        )
        summary_file.write_text(block, encoding="utf-8")
