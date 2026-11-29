# Step 14 - Limited conclusions

- The interventions changed behaviour in the tested deterministic fixtures only.
- T1: repeated no-progress calls stopped at the 3-call threshold with an explicit reason, and recovery succeeded when a fallback existed. One regression: a fault needing more than 3 retries now stops early when no fallback exists.
- T2: no false completion and no unnecessary steps in the tested fixtures; completion depends on the postcondition checker being correct.
- T3: the seeded incorrect artifacts were rejected; a failing validator causes a fail-closed rejection.
- These results do not show how often the failures occur in real agents and do not generalize to all real-agent systems. The live-agent experiment (T1) is the next source of evidence.
