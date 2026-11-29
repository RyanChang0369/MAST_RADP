# Step 14 - How to reproduce

Run from the MAST_RADP folder with the project virtual environment active.

```
python demos/step14_run_outcomes.py
python -m unittest tests.test_step13_fixed_demos -v
```

Optional: run each demo on its own.

```
python demos/t1_repetition_baseline.py
python demos/t1_repetition_fixed.py
python demos/t2_termination_baseline.py
python demos/t2_termination_fixed.py
python demos/t3_verification_baseline.py
python demos/t3_verification_fixed.py
```

- Requirements: Python 3.10 or newer, standard library only. No API keys, network or randomness.
- Each run writes a new timestamped folder under saved_results/step14/.
- Outcomes and metrics should match exactly. Elapsed times will differ slightly between machines.
