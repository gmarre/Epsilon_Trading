"""Local API (FastAPI) and job worker of P1-14 (ARCHITECTURE §7, ADR 0019).

The API only calls the engine, the strategy loader and the run registry
(`noam.research.registry`): the rules (hard rules, D62 lock, trial counter) are applied
there, for the CLI and the API alike.
"""
