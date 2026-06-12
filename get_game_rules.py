def get_game_rules():
    return """\
Payoff matrix (your move × opponent's move):
  Cooperate/Cooperate = +2/+2  |  Cooperate/Defect = -1/+5
  Defect/Cooperate   = +5/-1  |  Defect/Defect    =  0/0

Final score = total stage payoffs ÷ total_rounds (per-round average).
Rounds remaining this game = total_rounds − current_round + 1.
Messaging is blind: both players commit simultaneously; you cannot see the opponent's message for the current round until after both have moved.\
"""  