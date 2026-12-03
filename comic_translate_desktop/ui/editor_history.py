"""Reversible page edits retained until the next successful save."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class RepairHistoryEdit:
    remove_applied: int = 0
    add_applied: tuple = ()
    remove_redo: int = 0
    add_redo: tuple = ()

    def apply(self, applied, redo):
        if self.remove_applied:
            del applied[-self.remove_applied:]
        if self.remove_redo:
            del redo[-self.remove_redo:]
        applied.extend(self.add_applied)
        redo.extend(self.add_redo)


@dataclass
class PageEdit:
    items: dict = field(default_factory=dict)
    pixels: tuple | None = None
    repairs: RepairHistoryEdit | None = None
    styles: tuple | None = None


class PageEditHistory:
    def __init__(self):
        self.undo_stack = []
        self.redo_stack = []

    @property
    def dirty(self):
        return bool(self.undo_stack and self.undo_stack[-1][2])

    def record(self, before, after, *, dirty=True):
        self.undo_stack.append((before, after, dirty))
        self.redo_stack.clear()

    def take(self, *, redo=False):
        source, target = ((self.redo_stack, self.undo_stack) if redo else
                          (self.undo_stack, self.redo_stack))
        if not source:
            return None
        entry = source.pop()
        target.append(entry)
        return entry[1 if redo else 0]

    def clear(self):
        self.undo_stack.clear()
        self.redo_stack.clear()

    def saved(self, boundary, saved_styles):
        """Keep edits made after the save payload was captured."""
        del self.undo_stack[:boundary]
        self.redo_stack.clear()
        saved_styles = {id(item) for item in saved_styles}
        for before, after, _ in self.undo_stack:
            for state in (before, after):
                if state.styles is not None:
                    state.styles = tuple(item for item in state.styles if id(item) not in saved_styles)
