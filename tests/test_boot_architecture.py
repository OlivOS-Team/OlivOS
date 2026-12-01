"""阶段 C0/C5：模型分派与生命周期 seam 的架构门禁。"""

import re
from pathlib import Path

import OlivOS
from OlivOS.core.boot import bootModelAPI, bootRuntimeAPI
from test_boot_contract_matrix import MODEL_CONTRACT_CASES


ROOT = Path(__file__).resolve().parents[1]
BOOT_API_PATH = ROOT / 'OlivOS/core/boot/bootAPI.py'
MODEL_API_PATH = ROOT / 'OlivOS/core/boot/bootModelAPI.py'
RUNTIME_API_PATH = ROOT / 'OlivOS/core/boot/bootRuntimeAPI.py'


def test_model_handler_registry_covers_contract_matrix():
    assert set(bootModelAPI.MODEL_HANDLERS) == set(MODEL_CONTRACT_CASES)


def test_boot_api_has_no_inline_model_type_branches():
    source = BOOT_API_PATH.read_text(encoding='utf-8')
    assert re.findall(r"basic_conf_models_this\['type'\] == '([^']+)'", source) == []


def test_model_handlers_do_not_bypass_lifecycle_seam():
    source = MODEL_API_PATH.read_text(encoding='utf-8')
    assert 'start_unity' not in source
    assert 'threading.Thread' not in source
    assert 'bootAPI.stop_component' not in source
    assert re.search(r"(?<!ctx\.)stop_component\(", source) is None
    assert "'threading'" not in source
    assert "'processing'" not in source


def test_lifecycle_seam_lives_in_runtime_context():
    source = RUNTIME_API_PATH.read_text(encoding='utf-8')
    for name in (
        'def start_component',
        'def start_registered_component',
        'def start_auxiliary_task',
        'def stop_component',
        'def component_state',
        'def resolve_proc_mode',
    ):
        assert name in source
    assert 'def dispatch' in MODEL_API_PATH.read_text(encoding='utf-8')
    assert OlivOS.bootModelAPI.ModelResult.UNHANDLED
    assert bootRuntimeAPI.BootContext
