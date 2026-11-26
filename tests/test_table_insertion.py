import json
import unittest
from app.edits import EDIT_INSTRUCTION, normalize_target_format, validate_edits
from app.models import EditTarget

class TableInsertionTests(unittest.TestCase):
    def test_insert_operations_remain_json_for_both_native_targets(self):
        payload=json.dumps({'action':'insertAfter','tables':[{'title':'Muebles','rows':[['Ítem','Total'],['Mesa','**literal**']]}]},ensure_ascii=False)
        for target in ['word-table:p:0','word-insert:p:0']:
            self.assertEqual(normalize_target_format(target,'```json\n'+payload+'\n```','doc'),payload)
        self.assertIn('insertAfter',EDIT_INSTRUCTION)
        self.assertIn('word-insert:',EDIT_INSTRUCTION)
