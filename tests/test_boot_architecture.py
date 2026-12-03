"""阶段 C0/C5：模型分派与生命周期 seam 的架构门禁。"""

import re
from pathlib import Path
from types import SimpleNamespace

import OlivOS
from OlivOS.core.boot import bootControlAPI, bootModelAPI, bootRuntimeAPI
from test_boot_contract_matrix import MODEL_CONTRACT_CASES


ROOT = Path(__file__).resolve().parents[1]
BOOT_API_PATH = ROOT / 'OlivOS/core/boot/bootAPI.py'
MODEL_API_PATH = ROOT / 'OlivOS/core/boot/bootModelAPI.py'
CONTROL_API_PATH = ROOT / 'OlivOS/core/boot/bootControlAPI.py'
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


def test_boot_api_delegates_control_actions_to_dispatch():
    source = BOOT_API_PATH.read_text(encoding='utf-8')
    assert 'bootControlAPI.dispatch(ctx, rx_packet_data)' in source
    actions = set(re.findall(r"rx_packet_data\.action == '([^']+)'", source))
    assert actions == {'init'}


def test_control_api_uses_context_instead_of_local_registries():
    source = CONTROL_API_PATH.read_text(encoding='utf-8')
    assert 'Proc_dict' not in source
    assert 'Proc_Proc_dict' not in source
    assert 'main_control' not in source


def test_control_dispatch_unknown_action_returns_unhandled():
    ctx = bootRuntimeAPI.BootContext(
        config={'system': {}, 'models': {}},
        control=SimpleNamespace(control_queue=SimpleNamespace(put=lambda *a, **k: None)),
        queues={},
    )
    assert bootControlAPI.dispatch(ctx, SimpleNamespace(action='missing', key=None)) is \
        bootControlAPI.ControlResult.UNHANDLED
