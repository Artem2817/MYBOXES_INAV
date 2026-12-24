import json
from pathlib import Path
import tempfile
import unittest

from release_metadata import capabilities, changes_text, load_changes, selected_boards


class ReleaseMetadataTests(unittest.TestCase):
    def test_features_use_explicit_line_and_board_not_legacy_revision(self):
        for major in (9,10):
            for board in ('mini-v2','mini-v2-vib'):
                profile=capabilities(major,board)
                self.assertTrue(profile['escTelemetry'])
                self.assertEqual(profile['imuReserve'],board=='mini-v2-vib')
                self.assertEqual(profile['can'],major==10)

    def test_both_model_descriptions_required_for_publication(self):
        with self.assertRaises(ValueError):load_changes(None,required=True)
        with tempfile.TemporaryDirectory() as name:
            path=Path(name)/'changes.json'
            path.write_text(json.dumps({'mini-v2':'Исправление обычной платы.','mini-v2-vib':'Исправление только Vib.'}))
            data=load_changes(path,required=True)
            self.assertNotEqual(data['mini-v2'],data['mini-v2-vib'])
            for broken in ({'mini-v2':'One board only'}, {'mini-v2':'','mini-v2-vib':'Vib description'}, {'mini-v2':None,'mini-v2-vib':'Vib description'}):
                path.write_text(json.dumps(broken))
                with self.assertRaises(ValueError):load_changes(path,required=True)

    def test_plain_text_is_not_shell_or_html_execution(self):
        value=changes_text('<b>Изменения</b>: $(touch never-execute)')
        self.assertIn('$(touch never-execute)',value)
        self.assertNotIn('<b>',value)
        for invalid in ('','   ','x'*4001,'Описание\0недопустимо'):
            with self.assertRaises(ValueError):changes_text(invalid)

    def test_selected_model_versions_do_not_force_other_board_publication(self):
        self.assertEqual(selected_boards('mini-v2-vib'), ('mini-v2-vib',))
        self.assertEqual(set(selected_boards('both')), {'mini-v2','mini-v2-vib'})
        for value in ('', 'mini', 'all; command', 'mini-v2 mini-v2-vib'):
            with self.assertRaises(ValueError):
                selected_boards(value)
        with tempfile.TemporaryDirectory() as name:
            path=Path(name)/'changes.json'
            path.write_text(json.dumps({'mini-v2':'','mini-v2-vib':'Резервирование барометров Vib.'}))
            data=load_changes(path,required=True,boards=('mini-v2-vib',))
            self.assertEqual(data['mini-v2'],'')
            with self.assertRaises(ValueError):
                load_changes(path,required=True,boards=('mini-v2',))


if __name__=='__main__':unittest.main()
