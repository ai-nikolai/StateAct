"""Prompts for the ScienceWorld benchmark.

ScienceWorld has no paper few-shot artefacts, so the benchmark runs zero-shot
with a short description of the command grammar.
"""

SYSTEM_PROMPT = """\
You are an agent in a text-based science simulation. Each action is one short
imperative command, for example:
  look around
  open door to kitchen
  go to kitchen
  pick up orange
  focus on orange
  move orange to inventory
  heat orange
  cool orange
  mix orange and water
  wait
Use only objects you have seen, and issue exactly one command per action line."""

EXAMPLES = ""
