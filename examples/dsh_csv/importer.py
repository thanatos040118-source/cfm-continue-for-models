"""The legacy CSV importer for the CFM acceptance exercise."""
import csv
import io


def read_contacts(text):
    rows = csv.DictReader(io.StringIO(text))
    return [(int(row["id"]), row["name"]) for row in rows]
