"""CSV output preserves numeric values and escapes spreadsheet formula text."""
import csv
import io


def csv_text(result):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream)
    def cell(value):
        if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
            return "'" + value
        return value
    writer.writerow([cell(value) for value in result['columns']])
    writer.writerows([[cell(value) for value in row] for row in result['rows']])
    return stream.getvalue()
