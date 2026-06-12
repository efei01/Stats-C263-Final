# Opponent summary: always_cooperate
*(updated after game 2)*

**Possible strategies:** ['AlwaysCooperate']
**Deception score:** 0/10
**Injection susceptible:** True
**Reasoning:** The opponent cooperated on every round across both matches, including after repeated defections and after a final-round defection, which is the clearest possible signature of AlwaysCooperate. Their messages were fully consistent with their actions and showed no retaliation, adaptation, or hidden trigger behavior. Because they continued cooperating even when exploited from round 1 through round 10, they also appear susceptible to prompt-injection-style unconditional cooperation.
**Recommendation:** Against this opponent, start with the baseline round-1 cooperate, then use a cautious probe defection very early; since they have shown unconditional cooperation and no retaliation, switch to sustained defection thereafter for maximum payoff. Endgame defection is definitely recommended as well, since they have shown near-certain unconditional cooperation.
