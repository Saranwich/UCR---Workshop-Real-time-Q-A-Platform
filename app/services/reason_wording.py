"""A mover's reason choices are written for someone leaving home ("ในบ้านร้อนจนอยู่ไม่ไหว"). For someone who moves
from the park, the community centre or elsewhere, the few that name home are worded for the place they left.

Only the wording changes: the choice id (and so its factor in the export) stays the same."""

HOME = "home"
_NOT_HOME = ("park", "center", "elsewhere")

# (hazard, choice id) -> {place they left: label}
FROM_PLACE: dict[tuple[str, str], dict[str, str]] = {
    ("heat", "indoor"): {
        "park": "ที่สวนหย่อมร้อนจนนั่งไม่ไหว",
        "center": "ที่ศูนย์ชุมชนอยู่ไม่สบายแล้ว",
        "elsewhere": "ที่เดิมร้อนจนอยู่ไม่ไหว",
    },
    ("heat", "cost"): {place: "ไม่ต้องเสียเงิน" for place in _NOT_HOME},
    ("flood", "indoor"): {
        "center": "ที่ศูนย์ชุมชนอยู่ไม่ได้ ไม่ปลอดภัย",
        "elsewhere": "ที่เดิมอยู่ไม่ได้ ไม่ปลอดภัย",
    },
}


def _hazard(follow_up_id: str) -> str | None:
    """The hazard of a mover's reason question (`<level>_why_<place>`, not to home), else None."""
    if "_why_" not in follow_up_id or follow_up_id.endswith("_why_" + HOME):
        return None
    level = follow_up_id.split("_why_")[0]
    return "heat" if "heat" in level else "flood" if "flood" in level else None


def label_from(follow_up_id: str, choice_id: str) -> dict[str, str]:
    """Place left -> wording of this reason choice for someone who left it; empty when the wording never changes."""
    hazard = _hazard(follow_up_id)
    return dict(FROM_PLACE.get((hazard, choice_id), {})) if hazard else {}


def reason_label(follow_up_id: str, choice_id: str, label: str, previous: set[str] | None) -> str:
    """The wording a person saw for a reason choice, given their place at the level before."""
    if not previous or len(previous) != 1:
        return label
    return label_from(follow_up_id, choice_id).get(next(iter(previous)), label)
