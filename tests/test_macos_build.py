import importlib.util
from pathlib import Path
import pytest
import unicodedata
from receipt_calendar_matcher.dashboard import hash_json

spec = importlib.util.spec_from_file_location('macos_build', Path(__file__).parents[1]/'macos/build.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_runtime_identity_matches_dashboard_and_preserves_venv_path(tmp_path, form):
    root = tmp_path/unicodedata.normalize(form, '영수증 프로젝트'); root.mkdir(); (root/'config.yaml').write_text('{}')
    binary = tmp_path/'system-python'; binary.write_text(''); binary.chmod(0o700)
    venv = tmp_path/'venv/bin'; venv.mkdir(parents=True); python = venv/'python'; python.symlink_to(binary)
    settings = module.runtime_settings(root, python)
    assert settings['RootID'] == hash_json(unicodedata.normalize('NFC', str(root.resolve())))
    assert hash_json(str(root.resolve())) in (settings['RootID'], settings['RootIDDecomposed'])
    assert settings['PythonPath'] == str(python)
    assert settings['RootIDDecomposed'] == hash_json(unicodedata.normalize('NFD', str(root.resolve())))


def test_missing_configuration_is_not_silently_created(tmp_path):
    with pytest.raises(ValueError, match='config.yaml'):
        module.runtime_settings(tmp_path, Path('/usr/bin/python3'))
    assert not (tmp_path/'config.yaml').exists()
