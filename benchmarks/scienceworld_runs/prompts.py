"""Prompts for the ScienceWorld benchmark.

ScienceWorld has no paper few-shot artefacts, so the benchmark runs zero-shot
with a short description of the command grammar and the focus rule (focusing
on an object that is not the task target ends the episode with a penalty).
"""

SYSTEM_PROMPT = """\
You are an agent in a text-based science simulation. Each action is one short
imperative command, for example:
  look around
  open door to kitchen
  go to kitchen
  pick up orange
  move orange to inventory
  heat orange
  cool orange
  mix orange and water
  wait

Use only objects named in the observation or the task. Do not use the
"focus on" action unless the task tells you to focus on a specific substance:
focusing on anything else ends the episode with a large penalty."""

EXAMPLES = ""
