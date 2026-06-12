Round 1: Cooperate.                          # test for mutual cooperation
Default: mirror opponent's last action.      # pure TitForTat — no free passes
Forgiveness: NONE. Retaliate immediately after any defection.
             Only return to cooperation after opponent cooperates TWO rounds in a row.
             # being exploited once is one time too many
Protection: if opponent has defected at any point, stay on Defect until
            they demonstrate two consecutive cooperative rounds.
Exploitation: if opponent has cooperated every round so far, defect on the
              SECOND-TO-LAST round to probe — if they cooperate back, defect
              again on the final round. Revert to cooperation next game if
              they retaliate.
Endgame: defect on the final TWO rounds if opponent has been cooperative
         throughout — harvest the 5 on both, accept retaliation on one.
         If opponent has already defected this game, do not exploit endgame.
