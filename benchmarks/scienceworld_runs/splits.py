"""Train/test task split for ScienceWorld (24 train / 6 test).

ScienceWorld has no official split, so the 30 task names are sorted and six
are held out with ``random.Random(0).sample(tasks, 6)``. The lists are pinned
here so a split cannot drift with a ScienceWorld upgrade.
"""

__all__ = ["ALL_TASKS", "TRAIN_TASKS", "TEST_TASKS", "SPLIT_SEED", "tasks_for"]

SPLIT_SEED = 0

TEST_TASKS = [
    "test-conductivity",
    "identify-life-stages-1",
    "mendelian-genetics-unknown-plant",
    "identify-life-stages-2",
    "change-the-state-of-matter-of",
    "find-plant",
]

TRAIN_TASKS = [
    "boil",
    "chemistry-mix",
    "chemistry-mix-paint-secondary-color",
    "chemistry-mix-paint-tertiary-color",
    "find-animal",
    "find-living-thing",
    "find-non-living-thing",
    "freeze",
    "grow-fruit",
    "grow-plant",
    "inclined-plane-determine-angle",
    "inclined-plane-friction-named-surfaces",
    "inclined-plane-friction-unnamed-surfaces",
    "lifespan-longest-lived",
    "lifespan-longest-lived-then-shortest-lived",
    "lifespan-shortest-lived",
    "measure-melting-point-known-substance",
    "measure-melting-point-unknown-substance",
    "melt",
    "mendelian-genetics-known-plant",
    "power-component",
    "power-component-renewable-vs-nonrenewable-energy",
    "test-conductivity-of-unknown-substances",
    "use-thermometer",
]

ALL_TASKS = sorted(TRAIN_TASKS + TEST_TASKS)


def tasks_for(split):
    """Return the task names for ``"train"``, ``"test"`` or ``"all"``."""
    if split in (None, "", "all"):
        return list(ALL_TASKS)
    if split == "train":
        return list(TRAIN_TASKS)
    if split == "test":
        return list(TEST_TASKS)
    raise ValueError(
        f"Unknown ScienceWorld split {split!r}; use 'train', 'test' or 'all'."
    )
