"""Decode policy actions into engine orders that are legal in the observed frame."""

from . import frames as F, masks as M
from .vocab import ATTACK, CANCEL, CELL_TYPES, ITEMS, ITEM_TYPES, NOOP, PLACE, PRODUCE, SELECT_TYPES, SUPPORT, TYPES


def action(kind, *, item=-1, select=(), target_token=-1, target_cell=-1):
    return dict(type=kind, item=item, select=list(select), target_token=target_token, target_cell=target_cell)


def _queue_order(view, kind, item, cell):
    name, frame = ITEMS[item], view.frame
    place = {} if cell is None else dict(x=cell[0], y=cell[1])
    if kind == SUPPORT:
        return dict(actor=F.support_actor(frame), action="support", item=name, **place)
    for queue in F.queues(frame):
        if (kind == PRODUCE and name in M.producible(queue) or kind == CANCEL and name in M.cancellable(queue)
                or kind == PLACE and M.placeable(frame, queue) == name
                and F.placement_mask(frame, queue)[F.rel_cell(frame, *cell)]):
            return dict(actor=queue["actor"], action=TYPES[kind], queue=queue["type"], item=name, **place)
    return None


def decode(chosen, view):
    """Engine orders of one action. Anything the frame does not allow yields no order."""
    kind, item, index = chosen["type"], chosen["item"], chosen["target_cell"]
    if kind == NOOP or not view.types[kind] or kind in ITEM_TYPES and (item < 0 or not view.items[kind, item]):
        return []
    cell = None
    if kind in CELL_TYPES:
        if index < 0 or not view.cell_mask(kind, item)[index]:
            return []
        cell = F.abs_cell(view.frame, index)
    if kind in ITEM_TYPES:
        order = _queue_order(view, kind, item, cell)
        return [order] if order else []
    extra = {} if cell is None else dict(x=cell[0], y=cell[1])
    rows = [row for row in chosen["select"] if view.legal[row, kind]]
    if kind == ATTACK:
        target, fogged = view.enemy[chosen["target_token"]]
        rows = [row for row in rows if not fogged and view.can_attack(row, target["id"])]
        extra = dict(target=target["id"])
    return [dict(actor=view.own[row]["id"], action=TYPES[kind], **extra) for row in rows]


def latest_per_actor(batches):
    """The engine accepts one unit order per actor and reply, so a later action replaces an earlier one."""
    taken, kept = set(), []
    for orders in reversed(batches):
        fresh = [order for order in orders if "item" in order or order["actor"] not in taken]
        taken.update(order["actor"] for order in fresh if "item" not in order)
        kept.append(fresh)
    return kept[::-1]


def without_army(actions, view):
    """Drop army units from base policy actions. The army head alone commands them."""
    army = {row for row, actor in enumerate(view.own) if F.is_army_unit(actor)}
    kept = []
    for chosen in actions:
        if chosen["type"] in SELECT_TYPES:
            chosen = dict(chosen, select=[row for row in chosen["select"] if row not in army])
            if not chosen["select"]:
                continue
        kept.append(chosen)
    return kept
