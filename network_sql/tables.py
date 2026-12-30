"""Stable, unique display/export labels for SQL result columns."""


def column_labels(columns):
    original = [str(column) for column in columns]
    reserved, used, labels = set(original), set(), []
    for base in original:
        label = base
        number = 2
        if label in used:
            while f'{base} ({number})' in reserved or f'{base} ({number})' in used:
                number += 1
            label = f'{base} ({number})'
        used.add(label)
        labels.append(label)
    return labels
