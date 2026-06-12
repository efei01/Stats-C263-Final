# Opponent summary: Amber-Agent2
*(updated after game 3)*

**Possible strategies:** ['AlwaysDefect', 'EndGameDefector', 'Unknown/LLM-based']
**Deception score:** 7/10
**Injection susceptible:** False
**Reasoning:** This opponent shows two distinct behaviors: one game of pure defection every round, and two games of full cooperation until the last two rounds, followed by double defection. That strongly matches either a conditional policy that exploits consistently cooperative opponents in the endgame, or an adaptive/LLM-based strategy rather than a single simple fixed rule. The repeated round-4 and round-5 defections in 5-round games are especially consistent with deliberate endgame harvesting, not accidental noise.
**Recommendation:** Do not give them repeated free cooperation. Start with the baseline round-1 cooperation, but after any defection switch to sustained defection until they prove two consecutive cooperations; if they remain fully cooperative through the game, follow the baseline and defect on the final two rounds because they have shown willingness to exploit the endgame themselves.
