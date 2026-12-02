import config
from sources import Track


def load_all():
    data = config.load_json(config.PLAYLISTS_FILE, {})
    return data if isinstance(data, dict) else {}


def save_all(data):
    config.save_json(config.PLAYLISTS_FILE, data)


def names():
    return list(load_all().keys())


def tracks(name):
    return [Track.from_dict(d) for d in load_all().get(name, [])]


def create(name):
    data = load_all()
    data.setdefault(name, [])
    save_all(data)


def add(name, track):
    data = load_all()
    playlist = data.setdefault(name, [])
    if all(d.get("platform") != track.platform or str(d.get("id")) != track.id for d in playlist):
        playlist.append(track.to_dict())
        save_all(data)
        return True
    return False


def remove(name, index):
    data = load_all()
    playlist = data.get(name, [])
    if 0 <= index < len(playlist):
        playlist.pop(index)
        save_all(data)
        return True
    return False


def replace(name, new_tracks):
    data = load_all()
    data[name] = [t.to_dict() for t in new_tracks]
    save_all(data)


def rename(old, new):
    data = load_all()
    if old not in data or not new or new == old:
        return False
    if new in data:
        return False
    data[new] = data.pop(old)
    save_all(data)
    return True


def delete(name):
    data = load_all()
    if name not in data:
        return False
    data.pop(name)
    save_all(data)
    return True
