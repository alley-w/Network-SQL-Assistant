"""CSV output preserves numeric values and escapes spreadsheet formula text."""
import csv
import io
import math

from network_sql.tables import column_labels


def csv_text(result):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    def cell(value):
        if isinstance(value,float) and math.isnan(value):
            return None
        if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
            return "'" + value
        return value
    writer.writerow([cell(value) for value in column_labels(result['columns'])])
    writer.writerows([[cell(value) for value in row] for row in result['rows']])
    return stream.getvalue()
