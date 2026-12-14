from pathlib import Path


CHECKOUT = Path(__file__).resolve().parents[2]


def private_path(value):
    path = Path(value)
    if path.drive.startswith('\\\\'):
        raise ValueError('use a local data path')
    path = path.resolve()
    if path.drive.startswith('\\\\'):
        raise ValueError('use a local data path')
    if path.is_relative_to(CHECKOUT):
        raise ValueError('local data path must be outside the Git checkout')
    return path
