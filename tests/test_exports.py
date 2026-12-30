import csv
import io
import unittest

from network_sql.exports import csv_text


class CSVExportTests(unittest.TestCase):
    def test_formula_text_is_escaped_but_numbers_remain_numbers(self):
        result = {'columns':['=heading','value'], 'rows':[['  =SUM(A1:A2)',-5],['+cmd',3.5],['-text',None],['@formula','normal']]}
        rows = list(csv.reader(io.StringIO(csv_text(result))))
        self.assertEqual(rows[0],["'=heading",'value'])
        self.assertEqual(rows[1],["'  =SUM(A1:A2)",'-5'])
        self.assertEqual(rows[2],["'+cmd",'3.5'])
        self.assertEqual(rows[3],["'-text",''])
        self.assertEqual(rows[4],["'@formula",'normal'])

    def test_unicode_quotes_and_newlines_round_trip(self):
        rows=[['Montréal','a,"quote"\nand newline']]
        result={'columns':['site','text'],'rows':rows}
        self.assertEqual(list(csv.reader(io.StringIO(csv_text(result))))[1:],rows)


    def test_duplicate_columns_get_stable_unique_export_headers(self):
        from network_sql.tables import column_labels
        self.assertEqual(column_labels(['id','id']),['id','id (2)'])
        self.assertEqual(column_labels(['id','id','id (2)','id']),['id','id (3)','id (2)','id (4)'])
        text=csv_text({'columns':['id','id'],'rows':[[1,2]]})
        self.assertEqual(list(csv.reader(io.StringIO(text))),[['id','id (2)'],['1','2']])


    def test_dataframe_missing_values_export_as_empty_not_literal_nan(self):
        result={'columns':['missing','dataframe_missing','text','zero'],'rows':[[None,float('nan'),'nan',0]]}
        self.assertEqual(list(csv.reader(io.StringIO(csv_text(result))))[1],['','','nan','0'])
