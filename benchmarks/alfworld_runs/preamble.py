"""Zero-shot preamble for ALFWorld (no few-shot examples)."""

PREAMBLE = """\
Interact with a household to solve a task.

Actions are short imperative commands, for example:
  look
  inventory
  go to fridge 1
  open fridge 1
  take apple 1 from fridge 1
  put apple 1 in/on sidetable 1
  clean apple 1 with sinkbasin 1
  heat mug 1 with microwave 1

Every turn, first restate the goal, then reason, then give one action.
"""
