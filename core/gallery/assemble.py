"""The single wiring point. No experiment identifiers, test banks or history files."""

from conductor.library import Library
from inquiry.server import ReadingRoom

from .service import Components, LibraryView, Service


def compose(gateway, *, journal=None, replay=False, library=None):
    if replay and gateway.mode != "replay":
        raise ValueError("回放不得联网")
    desk = ReadingRoom(gateway)
    desk.inspector.folder, desk.inspector.replay = journal, replay
    if len(desk.ranker.rows) != 2516:
        raise RuntimeError("图片目录不一致")
    if desk.db.totals() != [6577, 20882]:
        raise RuntimeError("馆藏图版本不一致")
    lib = library or Library(desk.records, desk.index)
    view = LibraryView(lib.d, lib.numbers, lib.description, lib.retrieve)

    def visual(question, context, photo, caption):
        if photo is None:
            return desk.answer(question, context, None, caption)
        # Raw images have exactly one destination, the local image tool. Never fall through to text.
        out = desk.image_turn(question, {}, photo)
        if not out or not out.get("visual_lab", {}).get("no_network") or out["model"]["calls"]:
            raise ValueError("图片请求只能使用本机视觉能力")
        return out

    return Components(view, desk.db, gateway, desk.answer, visual, desk.vision, journal, replay)


def create(gateway, **kwargs):
    return Service(compose(gateway, **kwargs))
